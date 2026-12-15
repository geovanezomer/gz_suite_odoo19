# -*- coding: utf-8 -*-
"""Painel por perfil — fonte única dos números (upgrade clínico, D4, R1).

`gz.clinica.indicadores` alimenta a ação cliente OWL do painel
(`static/src/painel/`) e o indicador do MCP (`gz_calcular`, tarefa F1).
Contrato fixado na onda 0 (decisão §3.5) para que o núcleo, o caixa e o
repasse trabalhem em paralelo:

* `gz_painel(perfil, referencia)` — o RPC da tela;
* `_gz_periodo(referencia)` — mês até hoje × mesmo intervalo do mês
  anterior, em datas locais da filial ativa;
* `_gz_perfis()` — os perfis que o usuário tem (ÚNICO lugar com
  `has_group`);
* `_gz_cartoes(perfil, periodo, empresas)` e `_gz_acoes(...)` — GANCHOS:
  cada módulo acrescenta os seus com `res = super()...; res += [...]`;
* `_gz_semaforo(codigo, valor)` — faixas de `_gz_semaforo_padrao()`
  (o `SEMAFORO_PADRAO` daqui, que caixa e repasse ampliam por herança),
  sobrescritas pelo parâmetro JSON `gz_clinica.semaforo`;
* `gz_calcular(codigos, data_inicio, data_fim, company_ids,
  profissional_ids=None)` — o cálculo que o MCP reaproveita. Painel e MCP
  dão o mesmo número porque saem daqui.

**Os números saem do ambiente do usuário**, com as regras de acesso dele:
nada de elevação de privilégio neste arquivo (o auditor confere por
grep). O médico lê só as próprias consultas pela regra de
`security.xml`; o cartão de um modelo que o usuário não pode ler não é
montado (`has_access("read")`); e no perfil profissional o filtro
`profissional_id.user_id = uid` vale mesmo para quem também é gestor
(Q5: na aba dele, só o dele).

Definições (`parecer_gestao.md` §1, decisão §4.7):

* realizado = consulta `finalizada`, pela data local do atendimento;
* faltas = faltas ÷ (finalizadas + faltas) — canceladas e consultas
  ainda agendadas ficam fora (o MCP antigo dividia por tudo e
  subestimava);
* ocupação = minutos agendados não cancelados ÷ capacidade
  (`gz_capacidade_minutos`: faixas − ausências − fechamentos);
* NPS = % promotores − % detratores, pela data da avaliação.
"""
import json
import logging
from datetime import date, datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from .gz_selecoes import MOTIVOS_CONTATO

_logger = logging.getLogger(__name__)

#: Rótulo do mês por extenso (sem depender do idioma do servidor).
MESES = ("Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho",
         "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro")

#: Faixas de partida do semáforo — PONTO DE PARTIDA, não padrão de setor;
#: ajustáveis pelo parâmetro `gz_clinica.semaforo` (JSON, mesmo formato).
#: `codigo: [verde, amarelo, "maior"|"menor"]` ("maior" = quanto maior,
#: melhor; amarelo `None` = sem vermelho) ou
#: `codigo: {"faixa": [min_verde, max_verde, min_amarelo, max_amarelo]}`
#: (`None` = sem limite). O valor comparado é o do cartão, salvo onde o
#: comentário diz outro.
SEMAFORO_PADRAO = {
    # Gestão
    "atendimentos": [-5, -15, "maior"],          # variação % × mês anterior
    "faltas_pct": [8, 15, "menor"],
    "ocupacao_7d": {"faixa": [75, 90, 60, None]},
    "associados_ativos": [0, None, "maior"],     # saldo do mês
    "pacientes_risco_pct": [20, 35, "menor"],
    "receita_clinica": [-5, -15, "maior"],       # variação % × mês anterior
    "nps_90d": [50, 0, "maior"],
    # Recepção
    "agenda_hoje": [80, 60, "maior"],            # % confirmadas
    "amanha_sem_confirmacao": [0, None, "menor"],
    "na_clinica_agora": [15, 30, "menor"],       # maior espera, minutos
    # Profissional (sem placar: só o que é agenda, não desempenho)
    "minhas_faltas_pct": [8, 15, "menor"],
    "minha_ocupacao_7d": {"faixa": [75, 90, 60, None]},
}

#: Códigos aceitos por `gz_calcular` (o MCP, F1, monta em cima deles).
CODIGOS_CALCULO = (
    "atendimentos", "faltas_pct", "ocupacao_pct", "receita_clinica", "nps",
    "pacientes_novos", "associados_ativos", "associados_saldo",
    "pacientes_risco_pct",
)

#: Paciente dentro da clínica (chegou e ainda não saiu).
ESTADOS_NA_CLINICA = ("sala_espera", "aguardando_triagem", "em_triagem",
                      "aguardando_medico", "em_atendimento")
#: Chegou e ainda não foi chamado pelo profissional.
ESTADOS_AGUARDANDO = ("sala_espera", "aguardando_triagem", "em_triagem",
                      "aguardando_medico")
#: Eventos do contrato que entram e saem do saldo de associados.
# a saída desfeita pelo administrador (exceção) devolve a pessoa: equilibra a exclusão anulada
EVENTOS_ENTRADA = ("adesao", "inclusao", "exclusao_anulada")
# CLI-2 (pacote 0811p): a saída por idade grava a `exclusao` E o `saida_idade` (o porquê) — contar
# os dois dava 2 saídas para 1 pessoa; a exclusão basta
EVENTOS_SAIDA = ("cancelamento", "exclusao")

ROTULO_PERFIL = {"gestao": "Gestão", "recepcao": "Recepção",
                 "profissional": "Meu consultório"}


def _variacao(atual, anterior):
    """Variação % de `atual` sobre `anterior` (None sem base)."""
    if not anterior:
        return None
    return round(100.0 * (atual - anterior) / anterior, 1)


def _num(valor, casas=0):
    """Número no formato brasileiro: 3.208 / 11,2."""
    texto = "{:,.{c}f}".format(valor or 0, c=casas)
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


class GzClinicaIndicadores(models.AbstractModel):
    _name = "gz.clinica.indicadores"
    _description = "Indicadores da clínica (painel e MCP)"

    # ══════════════════════════════════════════════════════════════════
    # RPC da tela
    # ══════════════════════════════════════════════════════════════════
    @api.model
    def gz_painel(self, perfil=None, referencia=None):
        """RPC da ação OWL: os cartões do perfil pedido (ou do primeiro).

        Perfil que o usuário não tem cai no primeiro que ele tem: a aba é
        escolhida aqui, nunca pelo navegador.
        """
        perfis = self._gz_perfis()
        if perfil not in perfis:
            perfil = perfis[0] if perfis else False
        periodo = self._gz_periodo(referencia)
        empresas = self.env.companies
        cartoes, acoes = [], []
        if perfil:
            cartoes = [cartao for cartao
                       in self._gz_cartoes(perfil, periodo, empresas)
                       if self._gz_acao_legivel(cartao.get("acao"))]
            cartoes.sort(key=lambda cartao: cartao.get("sequencia", 0))
            acoes = [acao for acao in self._gz_acoes(perfil, periodo, empresas)
                     if self._gz_acao_legivel(acao.get("acao"))]
        return {
            "perfis": perfis,
            "rotulos": {p: ROTULO_PERFIL.get(p, p) for p in perfis},
            "perfil": perfil,
            "periodo": {chave: (valor.isoformat()
                                if isinstance(valor, date) else valor)
                        for chave, valor in periodo.items()},
            "empresas": empresas.mapped("name"),
            "cartoes": cartoes,
            "acoes": acoes,
        }

    @api.model
    def _gz_acao_legivel(self, acao):
        """O cartão (ou item da faixa) que abre um modelo sem ACL de
        leitura para o usuário não é montado — vale também para os
        cartões que outros módulos penduram no gancho."""
        modelo = isinstance(acao, dict) and acao.get("res_model")
        if not modelo:
            return True
        return modelo in self.env and self.env[modelo].has_access("read")

    @api.model
    def _gz_periodo(self, referencia=None):
        """Mês da `referencia` (padrão: hoje) até o dia de hoje, e o mesmo
        intervalo do mês anterior — datas locais da filial ativa."""
        hoje = self.env.company._gz_hoje()
        ref = fields.Date.to_date(referencia) if referencia else hoje
        inicio = ref.replace(day=1)
        fim_do_mes = inicio + relativedelta(months=1, days=-1)
        fim = min(hoje, fim_do_mes) if ref <= hoje else fim_do_mes
        inicio_ant = inicio - relativedelta(months=1)
        fim_ant = min(inicio_ant + relativedelta(days=(fim - inicio).days),
                      inicio - relativedelta(days=1))
        rotulo = "%s/%s" % (MESES[inicio.month - 1], inicio.year)
        if fim < fim_do_mes:
            rotulo += " (até dia %s)" % fim.day
        return {"inicio": inicio, "fim": fim, "inicio_ant": inicio_ant,
                "fim_ant": fim_ant, "hoje": hoje, "rotulo": rotulo}

    @api.model
    def _gz_perfis(self):
        """Perfis de painel que o usuário tem, na ordem das abas."""
        usuario = self.env.user
        perfis = []
        if usuario.has_group("gz_clinica.group_gestor"):
            perfis.append("gestao")
        if usuario.has_group("gz_clinica.group_recepcao"):
            perfis.append("recepcao")
        if (usuario.has_group("gz_clinica.group_medico")
                or usuario.has_group("gz_clinica.group_dentista")) \
                and self.env["hr.employee"].search_count(
                    [("user_id", "=", usuario.id)], limit=1):
            perfis.append("profissional")
        return perfis

    # ══════════════════════════════════════════════════════════════════
    # Ganchos
    # ══════════════════════════════════════════════════════════════════
    @api.model
    def _gz_cartoes(self, perfil, periodo, empresas):
        """GANCHO: `res = super()._gz_cartoes(...); res += [...]`.

        Aqui, os cartões do núcleo (decisão §4.7). Sequências de 10 em 10,
        com lugar para os módulos: 60 na recepção (caixa); o repasse usa 70
        na gestão e 60 no profissional (depois da produção, 55).
        """
        montar = {
            "gestao": self._gz_cartoes_gestao,
            "recepcao": self._gz_cartoes_recepcao,
            "profissional": self._gz_cartoes_profissional,
        }.get(perfil)
        return montar(periodo, empresas) if montar else []

    @api.model
    def _gz_acoes(self, perfil, periodo, empresas):
        """GANCHO da faixa "Precisa de ação": contagens que abrem a lista.

        Só entra o que tem quantidade. Gestão e recepção: Contatos a fazer
        por motivo (modelo da R2, lido pelo nome, tolera zero linhas) e
        detratores sem retorno; gestão: divergências da remessa. O perfil
        profissional não tem faixa (o que é dele já está nos cartões).
        """
        if perfil not in ("gestao", "recepcao"):
            return []
        res = []
        Contato = self.env["gz.clinica.contato.pendente"]
        if Contato.has_access("read"):
            rotulos = dict(MOTIVOS_CONTATO)
            dominio_empresa = ["|", ("company_id", "=", False),
                               ("company_id", "in", empresas.ids)]
            for motivo, quantidade in Contato._read_group(
                    dominio_empresa, ["motivo"], ["__count"]):
                if not motivo or not quantidade:
                    continue
                # A tela dos Contatos a fazer (R2), com os botões
                # "WhatsApp"/"Contatado", já aberta no motivo pelo painel
                # lateral — a recepção troca de motivo sem voltar ao painel
                # (integrador da onda 2; antes, uma lista crua sem a tela).
                acao = self._gz_acao_xmlid(
                    "gz_clinica.action_contatos_fazer", dominio_empresa)
                acao["context"] = dict(acao["context"],
                                       searchpanel_default_motivo=motivo)
                res.append({
                    "codigo": "contato_%s" % motivo,
                    "titulo": rotulos.get(motivo, motivo),
                    "quantidade": quantidade,
                    "acao": acao,
                })
        Consulta = self.env["gz.clinica.consulta"]
        if Consulta.has_access("read"):
            hoje = periodo["hoje"]
            dominio = [("company_id", "in", empresas.ids),
                       ("gz_nps_faixa", "=", "detrator"),
                       ("gz_nps_tratado", "=", False),
                       ("gz_nps_em", ">=", self._gz_utc(hoje - timedelta(89))),
                       ("gz_nps_em", "<", self._gz_utc(hoje + timedelta(1)))]
            quantidade = Consulta.search_count(dominio)
            if quantidade:
                res.append({
                    "codigo": "detratores_sem_retorno",
                    "titulo": self.env._("Detratores sem retorno (90 dias)"),
                    "quantidade": quantidade,
                    "acao": self._gz_janela(
                        self.env._("Detratores sem retorno"),
                        "gz.clinica.consulta", dominio),
                })
        Remessa = self.env["gz.clinica.convenio.remessa.linha"]
        if perfil == "gestao" and Remessa.has_access("read"):
            dominio = [("divergencia", "!=", False), ("resolvida", "=", False)]
            quantidade = Remessa.search_count(dominio)
            if quantidade:
                acao = self.env["ir.actions.act_window"]._for_xml_id(
                    "gz_clinica.action_remessa_divergencias")
                acao["domain"] = dominio
                res.append({
                    "codigo": "remessa_divergencias",
                    "titulo": self.env._("Divergências da remessa"),
                    "quantidade": quantidade,
                    "acao": acao,
                })
        return res

    # ══════════════════════════════════════════════════════════════════
    # Semáforo
    # ══════════════════════════════════════════════════════════════════
    @api.model
    def _gz_semaforo_padrao(self):
        """Faixas de partida. Caixa e repasse acrescentam as suas com
        `res = super()._gz_semaforo_padrao(); res["codigo"] = [...]`."""
        return dict(SEMAFORO_PADRAO)

    @api.model
    def _gz_semaforo(self, codigo, valor):
        """Cor do cartão ("verde", "amarelo", "vermelho") ou None.

        O parâmetro `gz_clinica.semaforo` (JSON) sobrescreve código a
        código; `null` desliga a cor daquele código. JSON inválido é
        ignorado (com aviso no log): a tela não pode cair por causa de uma
        vírgula na configuração.
        """
        if valor is None:
            return None
        regras = self._gz_semaforo_padrao()
        # `get_param` exige o ACL de administrador; `_get_param` lê o mesmo
        # valor (com o mesmo cache) sem a checagem — é configuração de
        # exibição, não dado de paciente.
        bruto = self.env["ir.config_parameter"]._get_param(
            "gz_clinica.semaforo")
        if bruto:
            try:
                extra = json.loads(bruto)
            except ValueError:
                extra = None
            if isinstance(extra, dict):
                regras.update(extra)
            else:
                _logger.warning("gz_clinica.semaforo não é um objeto JSON: "
                                "%r — valendo as faixas de partida.", bruto)
        return self._gz_cor(regras.get(codigo), valor)

    @staticmethod
    def _gz_cor(regra, valor):
        if isinstance(regra, dict):
            faixa = regra.get("faixa")
            if not isinstance(faixa, (list, tuple)) or len(faixa) != 4:
                return None

            def dentro(minimo, maximo):
                return ((minimo is None or valor >= minimo)
                        and (maximo is None or valor <= maximo))
            if dentro(faixa[0], faixa[1]):
                return "verde"
            if dentro(faixa[2], faixa[3]):
                return "amarelo"
            return "vermelho"
        if not isinstance(regra, (list, tuple)) or len(regra) != 3:
            return None
        verde, amarelo, sentido = regra
        if sentido == "maior":
            def melhor(limite):
                return valor >= limite
        elif sentido == "menor":
            def melhor(limite):
                return valor <= limite
        else:
            return None
        if verde is not None and melhor(verde):
            return "verde"
        if amarelo is None or melhor(amarelo):
            return "amarelo"
        return "vermelho"

    # ══════════════════════════════════════════════════════════════════
    # Fonte única dos números (painel e MCP)
    # ══════════════════════════════════════════════════════════════════
    @api.model
    def gz_calcular(self, codigos, data_inicio, data_fim, company_ids,
                    profissional_ids=None):
        """`{codigo: {"valor", "numerador", "denominador"}}`.

        :param codigos: subconjunto de `CODIGOS_CALCULO`
        :param data_inicio, data_fim: datas LOCAIS, inclusivas
        :param company_ids: empresas (ids ou recordset; vazio = as marcadas)
        :param profissional_ids: None = todos; lista = só esses
            profissionais (nos códigos de agenda e produção)

        Contagem sem divisão sai com `denominador` None. `associados_*` e
        `pacientes_risco_pct` não dependem do profissional; os associados
        são do GRUPO (o vínculo não tem empresa). Lê com as regras do
        usuário: modelo sem ACL levanta o erro de acesso normal.
        """
        calculos = {
            "atendimentos": self._gz_calc_atendimentos,
            "faltas_pct": self._gz_calc_faltas_pct,
            "ocupacao_pct": self._gz_calc_ocupacao_pct,
            "receita_clinica": self._gz_calc_receita_clinica,
            "nps": self._gz_calc_nps,
            "pacientes_novos": self._gz_calc_pacientes_novos,
            "associados_ativos": self._gz_calc_associados_ativos,
            "associados_saldo": self._gz_calc_associados_saldo,
            "pacientes_risco_pct": self._gz_calc_pacientes_risco_pct,
        }
        desconhecidos = [c for c in codigos if c not in calculos]
        if desconhecidos:
            raise UserError(self.env._(
                "Indicador desconhecido: %(codigos)s. Os válidos são: "
                "%(validos)s.", codigos=", ".join(map(str, desconhecidos)),
                validos=", ".join(CODIGOS_CALCULO)))
        if isinstance(company_ids, models.BaseModel):
            company_ids = company_ids.ids
        empresas = (self.env["res.company"].browse(list(company_ids))
                    if company_ids else self.env.companies)
        fuso = (self.env.company if self.env.company in empresas
                else empresas[:1])
        inicio = fields.Date.to_date(data_inicio)
        fim = fields.Date.to_date(data_fim)
        base = {
            "inicio": inicio, "fim": fim, "empresas": empresas,
            "de": self._gz_utc(inicio, fuso),
            "ate": self._gz_utc(fim + timedelta(days=1), fuso),
            "filtro": [("company_id", "in", empresas.ids)],
            "profissionais": None, "memo": {},
        }
        if profissional_ids is not None:
            if isinstance(profissional_ids, models.BaseModel):
                profissional_ids = profissional_ids.ids
            base["profissionais"] = list(profissional_ids)
            base["filtro"].append(
                ("profissional_id", "in", base["profissionais"]))
        return {codigo: calculos[codigo](base) for codigo in codigos}

    @staticmethod
    def _gz_resultado(valor, numerador=None, denominador=None):
        return {"valor": valor,
                "numerador": valor if numerador is None else numerador,
                "denominador": denominador}

    @staticmethod
    def _gz_no_periodo(base, campo="data_hora"):
        return [(campo, ">=", base["de"]), (campo, "<", base["ate"])]

    def _gz_estados(self, base):
        """Finalizadas e faltas do período (uma consulta para os dois)."""
        if "estados" not in base["memo"]:
            base["memo"]["estados"] = dict(
                self.env["gz.clinica.consulta"]._read_group(
                    base["filtro"] + self._gz_no_periodo(base)
                    + [("estado", "in", ("finalizada", "falta"))],
                    ["estado"], ["__count"]))
        return base["memo"]["estados"]

    def _gz_calc_atendimentos(self, base):
        return self._gz_resultado(self._gz_estados(base).get("finalizada", 0))

    def _gz_calc_faltas_pct(self, base):
        estados = self._gz_estados(base)
        faltas = estados.get("falta", 0)
        universo = faltas + estados.get("finalizada", 0)
        valor = round(100.0 * faltas / universo, 1) if universo else None
        return self._gz_resultado(valor, faltas, universo)

    def _gz_calc_ocupacao_pct(self, base):
        Consulta = self.env["gz.clinica.consulta"]
        [(agendados,)] = Consulta._read_group(
            base["filtro"] + self._gz_no_periodo(base)
            + [("estado", "!=", "cancelada")], [], ["duracao_minutos:sum"])
        # A capacidade é calculada pelo motor da agenda com privilégio; a
        # busca aqui, com as regras do usuário, é o que limita a quem ele
        # pode ver (um id de outra filial passado pelo RPC não entra).
        dominio = [("company_id", "in", base["empresas"].ids)]
        if base["profissionais"] is not None:
            dominio.append(("id", "in", base["profissionais"]))
        else:
            dominio.append(("is_profissional_saude", "=", True))
        profissionais = self.env["hr.employee"].search(dominio)
        capacidade = sum(Consulta.gz_capacidade_minutos(
            profissionais, base["inicio"], base["fim"]).values())
        agendados = agendados or 0
        valor = (round(100.0 * agendados / capacidade, 1)
                 if capacidade else None)
        return self._gz_resultado(valor, agendados, capacidade)

    def _gz_calc_receita_clinica(self, base):
        [(total,)] = self.env["gz.clinica.consulta.procedimento"]._read_group(
            base["filtro"] + self._gz_no_periodo(base)
            + [("consulta_id.estado", "=", "finalizada")], [], ["total:sum"])
        return self._gz_resultado(round(total or 0.0, 2))

    def _gz_calc_nps(self, base):
        """Pela data da AVALIAÇÃO (`gz_nps_em`), não da consulta."""
        faixas = dict(self.env["gz.clinica.consulta"]._read_group(
            base["filtro"] + self._gz_no_periodo(base, "gz_nps_em")
            + [("gz_nps_faixa", "!=", False)], ["gz_nps_faixa"], ["__count"]))
        respostas = sum(faixas.values())
        saldo = faixas.get("promotor", 0) - faixas.get("detrator", 0)
        valor = round(100.0 * saldo / respostas, 1) if respostas else None
        return self._gz_resultado(valor, saldo, respostas)

    def _gz_calc_pacientes_novos(self, base):
        """Pacientes cuja PRIMEIRA consulta finalizada na rede caiu no
        período (não o cadastro criado, como o MCP antigo contava)."""
        consultas = self.env["gz.clinica.consulta"].search(
            base["filtro"] + self._gz_no_periodo(base)
            + [("estado", "=", "finalizada")]
            + self._gz_no_periodo(base, "paciente_id.gz_primeira_consulta_em"))
        novos = {c.paciente_id.id for c in consultas
                 if c.data_hora == c.paciente_id.gz_primeira_consulta_em}
        return self._gz_resultado(len(novos))

    def _gz_calc_associados_ativos(self, base):
        [(pessoas,)] = self.env["gz.clinica.paciente.convenio"]._read_group(
            [("ativo", "=", True)], [], ["paciente_id:count_distinct"])
        return self._gz_resultado(pessoas or 0)

    def _gz_calc_associados_saldo(self, base):
        """(adesão + inclusão) − (cancelamento + exclusão; a saída por idade é uma exclusão)
        no período — eventos do contrato, do Grupo."""
        tipos = dict(self.env["gz.clinica.vinculo.evento"]._read_group(
            self._gz_no_periodo(base, "data")
            + [("tipo", "in", EVENTOS_ENTRADA + EVENTOS_SAIDA)],
            ["tipo"], ["__count"]))
        entradas = sum(tipos.get(t, 0) for t in EVENTOS_ENTRADA)
        saidas = sum(tipos.get(t, 0) for t in EVENTOS_SAIDA)
        return self._gz_resultado(entradas - saidas)

    def _gz_calc_pacientes_risco_pct(self, base):
        """Em risco ÷ (ativos + em risco), por unidade e área, na data de
        hoje (o relatório "Situação dos pacientes")."""
        situacoes = dict(self.env["gz.clinica.relatorio.paciente"]._read_group(
            [("company_id", "in", base["empresas"].ids),
             ("situacao", "in", ("ativo", "em_risco"))],
            ["situacao"], ["__count"]))
        risco = situacoes.get("em_risco", 0)
        universo = risco + situacoes.get("ativo", 0)
        valor = round(100.0 * risco / universo, 1) if universo else None
        return self._gz_resultado(valor, risco, universo)

    # ══════════════════════════════════════════════════════════════════
    # Cartões do núcleo
    # ══════════════════════════════════════════════════════════════════
    @api.model
    def _gz_cartao(self, codigo, perfil, sequencia, titulo, valor, formato,
                   formula, valor_texto=None, comparacao=None, semaforo=None,
                   acao=False, escopo="empresa"):
        return {"codigo": codigo, "perfil": perfil, "sequencia": sequencia,
                "titulo": titulo, "valor": valor, "formato": formato,
                "valor_texto": valor_texto, "comparacao": comparacao,
                "formula": formula, "semaforo": semaforo, "acao": acao,
                "escopo": escopo}

    def _gz_cartoes_gestao(self, periodo, empresas):
        """Empresas marcadas; mês até hoje × mesmo intervalo anterior."""
        Consulta = self.env["gz.clinica.consulta"]
        if not Consulta.has_access("read"):
            return []
        perfil, ids = "gestao", empresas.ids
        hoje = periodo["hoje"]
        atual = self.gz_calcular(["atendimentos", "faltas_pct"],
                                 periodo["inicio"], periodo["fim"], ids)
        anterior = self.gz_calcular(["atendimentos"], periodo["inicio_ant"],
                                    periodo["fim_ant"], ids)
        no_mes = self._gz_dominio_periodo(periodo["inicio"], periodo["fim"])
        res = []
        n = atual["atendimentos"]["valor"]
        variacao = _variacao(n, anterior["atendimentos"]["valor"])
        res.append(self._gz_cartao(
            "atendimentos", perfil, 10,
            self.env._("Atendimentos realizados"), n, "int",
            self.env._("Consultas finalizadas de %(de)s a %(ate)s, "
                       "comparadas com o mesmo intervalo do mês anterior.",
                       de=periodo["inicio"].strftime("%d/%m"),
                       ate=periodo["fim"].strftime("%d/%m")),
            comparacao=variacao,
            semaforo=self._gz_semaforo("atendimentos", variacao),
            acao=self._gz_janela(
                self.env._("Atendimentos realizados"), "gz.clinica.consulta",
                [("company_id", "in", ids), ("estado", "=", "finalizada")]
                + no_mes)))
        faltas = atual["faltas_pct"]
        res.append(self._gz_cartao(
            "faltas_pct", perfil, 20, self.env._("Faltas"), faltas["valor"],
            "pct",
            self.env._("Faltas ÷ (finalizadas + faltas) no período: "
                       "%(f)s de %(t)s. Canceladas e consultas ainda "
                       "agendadas não entram na conta.",
                       f=faltas["numerador"], t=faltas["denominador"]),
            semaforo=self._gz_semaforo("faltas_pct", faltas["valor"]),
            acao=self._gz_janela(
                self.env._("Faltas no período"), "gz.clinica.consulta",
                [("company_id", "in", ids), ("estado", "=", "falta")]
                + no_mes)))
        res.append(self._gz_cartao_ocupacao(
            "ocupacao_7d", perfil, 30,
            self.env._("Ocupação dos próximos 7 dias"), hoje, ids))
        res += self._gz_cartao_associados(perfil, periodo)
        if self.env["gz.clinica.relatorio.paciente"].has_access("read"):
            risco = self.gz_calcular(["pacientes_risco_pct"], hoje, hoje,
                                     ids)["pacientes_risco_pct"]
            res.append(self._gz_cartao(
                "pacientes_risco_pct", perfil, 50,
                self.env._("Pacientes em risco"), risco["valor"], "pct",
                self.env._("Em risco ÷ (ativos + em risco), por unidade e "
                           "área, pelas janelas de cada unidade: %(r)s de "
                           "%(t)s.", r=risco["numerador"],
                           t=risco["denominador"]),
                semaforo=self._gz_semaforo("pacientes_risco_pct",
                                           risco["valor"]),
                acao=self._gz_acao_xmlid(
                    "gz_clinica.action_rel_pacientes",
                    [("company_id", "in", ids),
                     ("situacao", "=", "em_risco")])))
        if self.env["gz.clinica.consulta.procedimento"].has_access("read"):
            receita = self.gz_calcular(
                ["receita_clinica"], periodo["inicio"], periodo["fim"],
                ids)["receita_clinica"]["valor"]
            receita_ant = self.gz_calcular(
                ["receita_clinica"], periodo["inicio_ant"], periodo["fim_ant"],
                ids)["receita_clinica"]["valor"]
            variacao = _variacao(receita, receita_ant)
            res.append(self._gz_cartao(
                "receita_clinica", perfil, 60,
                self.env._("Cobrado de pacientes"), receita, "brl",
                self.env._("Soma do valor do paciente × quantidade nos "
                           "procedimentos das consultas finalizadas no "
                           "período, comparada com o mesmo intervalo do mês "
                           "anterior."),
                comparacao=variacao,
                semaforo=self._gz_semaforo("receita_clinica", variacao),
                acao=self._gz_acao_xmlid(
                    "gz_clinica.action_rel_procedimentos",
                    [("company_id", "in", ids),
                     ("consulta_id.estado", "=", "finalizada")] + no_mes)))
        nps = self.gz_calcular(["nps"], hoje - timedelta(days=89), hoje,
                               ids)["nps"]
        res.append(self._gz_cartao(
            "nps_90d", perfil, 80, self.env._("NPS (90 dias)"), nps["valor"],
            "int",
            self.env._("%% de promotores (nota 9–10) − %% de detratores "
                       "(0–6) nas avaliações dos últimos 90 dias: %(n)s "
                       "respostas.", n=nps["denominador"]),
            valor_texto=None if nps["valor"] is not None
            else self.env._("Sem avaliações"),
            semaforo=self._gz_semaforo("nps_90d", nps["valor"]),
            acao=self._gz_janela(
                self.env._("Avaliações dos últimos 90 dias"),
                "gz.clinica.consulta",
                [("company_id", "in", ids), ("gz_nps_faixa", "!=", False)]
                + self._gz_dominio_periodo(hoje - timedelta(days=89), hoje,
                                           "gz_nps_em"))))
        return res

    def _gz_cartao_associados(self, perfil, periodo):
        """Associados do Grupo e saldo do mês (sem empresa no vínculo)."""
        if not self.env["gz.clinica.paciente.convenio"].has_access("read"):
            return []
        codigos = ["associados_ativos"]
        com_saldo = self.env["gz.clinica.vinculo.evento"].has_access("read")
        if com_saldo:
            codigos.append("associados_saldo")
        calc = self.gz_calcular(codigos, periodo["inicio"], periodo["fim"], [])
        ativos = calc["associados_ativos"]["valor"]
        saldo = calc["associados_saldo"]["valor"] if com_saldo else None
        texto = None
        if saldo is not None:
            texto = self.env._("%(n)s · saldo %(s)s", n=_num(ativos),
                               s=("+" if saldo > 0 else "") + _num(saldo))
        return [self._gz_cartao(
            "associados_ativos", perfil, 40,
            self.env._("Associados ativos"), ativos, "int",
            self.env._("Pessoas com vínculo ativo no convênio (todo o "
                       "Grupo). Saldo do mês = (adesões + inclusões) − "
                       "(cancelamentos + exclusões + saídas por idade)."),
            valor_texto=texto,
            semaforo=self._gz_semaforo("associados_ativos", saldo),
            acao=self._gz_janela(
                self.env._("Associados ativos"),
                "gz.clinica.paciente.convenio", [("ativo", "=", True)]),
            escopo="grupo")]

    def _gz_cartao_ocupacao(self, codigo, perfil, sequencia, titulo, hoje,
                            ids, profissional_ids=None, dominio_extra=()):
        """Próximos 7 dias (D14): o número aponta buraco que ainda dá para
        preencher; o histórico fica no relatório de ocupação."""
        fim = hoje + timedelta(days=6)
        ocupacao = self.gz_calcular(["ocupacao_pct"], hoje, fim, ids,
                                    profissional_ids)["ocupacao_pct"]
        return self._gz_cartao(
            codigo, perfil, sequencia, titulo, ocupacao["valor"], "pct",
            self.env._("Minutos agendados (sem as canceladas) ÷ minutos "
                       "oferecidos na agenda (faixas − ausências − "
                       "fechamentos), de hoje a %(ate)s: %(a)s de %(c)s "
                       "min.", ate=fim.strftime("%d/%m"),
                       a=_num(ocupacao["numerador"]),
                       c=_num(ocupacao["denominador"])),
            valor_texto=None if ocupacao["valor"] is not None
            else self.env._("Sem agenda cadastrada"),
            semaforo=self._gz_semaforo(codigo, ocupacao["valor"]),
            acao=self._gz_janela(
                titulo, "gz.clinica.consulta",
                [("company_id", "in", ids), ("estado", "!=", "cancelada")]
                + list(dominio_extra) + self._gz_dominio_periodo(hoje, fim),
                visoes=("calendar", "list", "form")))

    def _gz_cartoes_recepcao(self, periodo, empresas):
        """O dia da recepção, nas empresas marcadas."""
        Consulta = self.env["gz.clinica.consulta"]
        if not Consulta.has_access("read"):
            return []
        perfil, ids = "recepcao", empresas.ids
        hoje = periodo["hoje"]
        da_empresa = [("company_id", "in", ids)]
        res = []

        # Agenda de hoje: não canceladas; confirmada = respondeu "sim" ou
        # já chegou (presença confirma).
        de_hoje = da_empresa + self._gz_dominio_periodo(hoje, hoje) \
            + [("estado", "!=", "cancelada")]
        total = Consulta.search_count(de_hoje)
        confirmadas = Consulta.search_count(de_hoje + [
            "|", ("gz_confirmada", "=", "confirmada"),
            ("estado", "not in", ("agendada", "falta"))])
        pct = round(100.0 * confirmadas / total, 1) if total else None
        res.append(self._gz_cartao(
            "agenda_hoje", perfil, 10, self.env._("Agenda de hoje"), total,
            "int",
            self.env._("Consultas de hoje (sem as canceladas) e quantas "
                       "estão confirmadas: o paciente respondeu \"sim\" ou "
                       "já chegou."),
            valor_texto=self.env._("%(n)s agendadas · %(p)s%% confirmadas",
                                   n=total, p=_num(pct or 0)),
            semaforo=self._gz_semaforo("agenda_hoje", pct),
            acao=self._gz_janela(self.env._("Agenda de hoje"),
                                 "gz.clinica.consulta", de_hoje)))

        amanha = hoje + timedelta(days=1)
        dominio = da_empresa + self._gz_dominio_periodo(amanha, amanha) + [
            ("estado", "=", "agendada"), ("gz_confirmada", "!=", "confirmada")]
        quantidade = Consulta.search_count(dominio)
        res.append(self._gz_cartao(
            "amanha_sem_confirmacao", perfil, 20,
            self.env._("Amanhã sem confirmação"), quantidade, "int",
            self.env._("Consultas de amanhã ainda agendadas sem a "
                       "confirmação \"Confirmada\" (aguardando resposta, sem "
                       "pedido ou avisou que não vem)."),
            semaforo=self._gz_semaforo("amanha_sem_confirmacao", quantidade),
            acao=self._gz_janela(self.env._("Amanhã sem confirmação"),
                                 "gz.clinica.consulta", dominio)))

        dominio = da_empresa + [("estado", "in", ESTADOS_NA_CLINICA)] \
            + self._gz_dominio_periodo(hoje, hoje, "hora_checkin")
        presentes = Consulta.search_fetch(dominio, ["estado", "hora_checkin",
                                                    "hora_chamada"])
        agora = fields.Datetime.now()
        esperas = [(agora - c.hora_checkin).total_seconds() / 60.0
                   for c in presentes
                   if c.estado in ESTADOS_AGUARDANDO and c.hora_checkin
                   and not c.hora_chamada]
        maior = int(max(esperas, default=0))
        res.append(self._gz_cartao(
            "na_clinica_agora", perfil, 30, self.env._("Na clínica agora"),
            len(presentes), "int",
            self.env._("Pacientes que fizeram check-in hoje e ainda não "
                       "saíram, e a maior espera entre o check-in e a "
                       "chamada de quem ainda não foi chamado."),
            valor_texto=self.env._("%(n)s · maior espera %(m)s min",
                                   n=len(presentes), m=maior),
            semaforo=self._gz_semaforo("na_clinica_agora", maior),
            acao=self._gz_janela(self.env._("Na clínica agora"),
                                 "gz.clinica.consulta", dominio)))

        faltas = Consulta.search(
            da_empresa + [("estado", "=", "falta")]
            + self._gz_dominio_periodo(hoje - timedelta(days=7), hoje))
        remarcadas = Consulta.search(
            [("gz_remarcada_de_id", "in", faltas.ids)]).gz_remarcada_de_id
        pendentes = faltas - remarcadas
        res.append(self._gz_cartao(
            "faltas_sem_remarcar_7d", perfil, 40,
            self.env._("Faltas sem remarcação (7 dias)"), len(pendentes),
            "int",
            self.env._("Faltas dos últimos 7 dias que ainda não têm "
                       "consulta remarcada a partir delas."),
            acao=self._gz_janela(self.env._("Faltas sem remarcação"),
                                 "gz.clinica.consulta",
                                 [("id", "in", pendentes.ids)])))

        dominio = da_empresa + [("gz_retorno_pendente", "=", True),
                                ("gz_retorno_previsto", "<=", hoje.isoformat())]
        res.append(self._gz_cartao(
            "retornos_vencidos", perfil, 50,
            self.env._("Retornos vencidos"), Consulta.search_count(dominio),
            "int",
            self.env._("Consultas finalizadas com retorno previsto até hoje "
                       "e nenhum retorno agendado."),
            acao=self._gz_janela(self.env._("Retornos vencidos"),
                                 "gz.clinica.consulta", dominio)))

        res.append(self._gz_cartao_aniversariantes(perfil, hoje))
        res += self._gz_cartao_solicitacoes(perfil, ids)
        return res

    def _gz_cartao_aniversariantes(self, perfil, hoje):
        """Aniversário de hoje a hoje+6 de quem é paciente ativo ou em
        risco, ou associado ativo (o paciente é do Grupo)."""
        dias = [hoje + timedelta(days=i) for i in range(7)]
        por_dia = []
        for dia in dias:
            por_dia += [
                "&", ("data_nascimento.month_number", "=", dia.month),
                ("data_nascimento.day_of_month", "=", dia.day)]
        dominio = ["|"] * (len(dias) - 1) + por_dia + [
            ("is_paciente", "=", True), ("falecido", "=", False),
            "|", ("tem_convenio_ativo", "=", True),
            ("gz_situacao_paciente", "in", ("ativo", "em_risco"))]
        return self._gz_cartao(
            "aniversariantes_semana", perfil, 70,
            self.env._("Aniversariantes da semana"),
            self.env["res.partner"].search_count(dominio), "int",
            self.env._("Pacientes ativos, em risco ou associados ativos que "
                       "fazem aniversário de hoje a %(ate)s.",
                       ate=dias[-1].strftime("%d/%m")),
            acao=self._gz_janela(self.env._("Aniversariantes da semana"),
                                 "res.partner", dominio),
            escopo="grupo")

    def _gz_cartao_solicitacoes(self, perfil, ids):
        """Pedidos do portal aguardando conferência + autorizações de
        convênio aguardando resposta (estados de `portal_autonomia.py` e
        `consentimento_autorizacao.py`, filtros de trabalho das telas)."""
        Solicitacao = self.env["gz.clinica.solicitacao.cadastro"]
        Autorizacao = self.env["gz.clinica.pre.autorizacao"]
        pode_sol = Solicitacao.has_access("read")
        pode_aut = Autorizacao.has_access("read")
        if not (pode_sol or pode_aut):
            return []
        dom_sol = [("company_id", "in", ids), ("estado", "=", "pendente")]
        dom_aut = [("company_id", "in", ids), ("estado", "=", "solicitado")]
        n_sol = Solicitacao.search_count(dom_sol) if pode_sol else 0
        n_aut = Autorizacao.search_count(dom_aut) if pode_aut else 0
        if n_sol or not pode_aut:
            acao = self._gz_acao_xmlid("gz_clinica.action_solicitacao",
                                       dom_sol)
        else:
            acao = self._gz_acao_xmlid("gz_clinica.action_pre_autorizacao",
                                       dom_aut)
        return [self._gz_cartao(
            "solicitacoes_pendentes", perfil, 80,
            self.env._("Solicitações pendentes"), n_sol + n_aut, "int",
            self.env._("Alterações cadastrais pedidas pelo portal "
                       "aguardando conferência + autorizações de convênio "
                       "aguardando resposta. O clique abre as do portal "
                       "(ou as autorizações, quando não há pedido do "
                       "portal)."),
            valor_texto=self.env._("%(s)s do portal · %(a)s autorizações",
                                   s=n_sol, a=n_aut),
            acao=acao)]

    def _gz_meus_profissionais(self):
        """Profissionais (hr.employee) do usuário nas empresas marcadas."""
        return self.env["hr.employee"].search(
            [("user_id", "=", self.env.uid)])

    def _gz_cartoes_profissional(self, periodo, empresas):
        """Só o próprio, mesmo para quem é gestor (Q5). Sem NPS do
        profissional (`hr_employee_views.xml`: números para conversa,
        não para placar)."""
        Consulta = self.env["gz.clinica.consulta"]
        profissionais = self._gz_meus_profissionais()
        if not profissionais or not Consulta.has_access("read"):
            return []
        perfil, ids, prof_ids = "profissional", empresas.ids, profissionais.ids
        hoje = periodo["hoje"]
        meus = [("company_id", "in", ids),
                ("profissional_id.user_id", "=", self.env.uid)]
        res = []

        de_hoje = meus + self._gz_dominio_periodo(hoje, hoje) \
            + [("estado", "!=", "cancelada")]
        estados = dict(Consulta._read_group(de_hoje, ["estado"], ["__count"]))
        total = sum(estados.values())
        atendidos = estados.get("finalizada", 0)
        aguardando = sum(estados.get(e, 0) for e in ESTADOS_AGUARDANDO)
        res.append(self._gz_cartao(
            "meus_hoje", perfil, 10, self.env._("Meus pacientes hoje"), total,
            "int",
            self.env._("Minhas consultas de hoje (sem as canceladas): "
                       "quantas já atendi e quantas estão aguardando."),
            valor_texto=self.env._(
                "%(n)s agendados · %(a)s atendidos · %(e)s aguardando",
                n=total, a=atendidos, e=aguardando),
            acao=self._gz_janela(self.env._("Meus pacientes hoje"),
                                 "gz.clinica.consulta", de_hoje)))

        atual = self.gz_calcular(["atendimentos", "faltas_pct"],
                                 periodo["inicio"], periodo["fim"], ids,
                                 prof_ids)
        anterior = self.gz_calcular(["atendimentos"], periodo["inicio_ant"],
                                    periodo["fim_ant"], ids, prof_ids)
        no_mes = self._gz_dominio_periodo(periodo["inicio"], periodo["fim"])
        n = atual["atendimentos"]["valor"]
        res.append(self._gz_cartao(
            "meus_atendimentos_mes", perfil, 20,
            self.env._("Meus atendimentos no mês"), n, "int",
            self.env._("Minhas consultas finalizadas de %(de)s a %(ate)s, "
                       "comparadas com o mesmo intervalo do mês anterior.",
                       de=periodo["inicio"].strftime("%d/%m"),
                       ate=periodo["fim"].strftime("%d/%m")),
            comparacao=_variacao(n, anterior["atendimentos"]["valor"]),
            acao=self._gz_janela(
                self.env._("Meus atendimentos"), "gz.clinica.consulta",
                meus + [("estado", "=", "finalizada")] + no_mes)))
        faltas = atual["faltas_pct"]
        res.append(self._gz_cartao(
            "minhas_faltas_pct", perfil, 30,
            self.env._("Faltas dos meus pacientes"), faltas["valor"], "pct",
            self.env._("Faltas ÷ (finalizadas + faltas) nas minhas consultas "
                       "do período: %(f)s de %(t)s.",
                       f=faltas["numerador"], t=faltas["denominador"]),
            semaforo=self._gz_semaforo("minhas_faltas_pct", faltas["valor"]),
            acao=self._gz_janela(
                self.env._("Minhas faltas"), "gz.clinica.consulta",
                meus + [("estado", "=", "falta")] + no_mes)))

        dominio = meus + [
            ("gz_retorno_pendente", "=", True),
            ("gz_retorno_previsto", "<=",
             (hoje + timedelta(days=7)).isoformat())]
        res.append(self._gz_cartao(
            "meus_retornos_pendentes", perfil, 40,
            self.env._("Retornos que pedi e não foram marcados"),
            Consulta.search_count(dominio), "int",
            self.env._("Minhas consultas finalizadas com retorno previsto "
                       "até %(ate)s e nenhum retorno agendado.",
                       ate=(hoje + timedelta(days=7)).strftime("%d/%m")),
            acao=self._gz_janela(self.env._("Meus retornos pendentes"),
                                 "gz.clinica.consulta", dominio)))

        res.append(self._gz_cartao_ocupacao(
            "minha_ocupacao_7d", perfil, 50,
            self.env._("Minha agenda nos próximos 7 dias"), hoje, ids,
            prof_ids, [("profissional_id.user_id", "=", self.env.uid)]))

        if self.env["gz.clinica.consulta.procedimento"].has_access("read"):
            producao = self.gz_calcular(
                ["receita_clinica"], periodo["inicio"], periodo["fim"], ids,
                prof_ids)["receita_clinica"]["valor"]
            producao_ant = self.gz_calcular(
                ["receita_clinica"], periodo["inicio_ant"], periodo["fim_ant"],
                ids, prof_ids)["receita_clinica"]["valor"]
            res.append(self._gz_cartao(
                "minha_producao_mes", perfil, 55,
                self.env._("Minha produção no mês"), producao, "brl",
                self.env._("Valor cobrado dos pacientes (valor do paciente × "
                           "quantidade) nos procedimentos das minhas "
                           "consultas finalizadas no período."),
                comparacao=_variacao(producao, producao_ant),
                acao=self._gz_acao_xmlid(
                    "gz_clinica.action_minha_producao",
                    [("company_id", "in", ids),
                     ("profissional_id.user_id", "=", self.env.uid),
                     ("consulta_id.estado", "=", "finalizada")] + no_mes)))

        Plano = self.env["gz.clinica.plano.tratamento"]
        if (profissionais.filtered(lambda p: p.tipo_profissional == "dentista")
                and Plano.has_access("read")):
            dominio = [("company_id", "in", ids),
                       ("profissional_id.user_id", "=", self.env.uid),
                       ("estado", "=", "apresentado")]
            [(quantidade, valor)] = Plano._read_group(
                dominio, [], ["__count", "valor_final:sum"])
            res.append(self._gz_cartao(
                "meus_orcamentos_abertos", perfil, 80,
                self.env._("Meus orçamentos em aberto"), quantidade, "int",
                self.env._("Planos de tratamento apresentados ao paciente e "
                           "ainda sem decisão (nem aprovados, nem "
                           "recusados)."),
                valor_texto=self.env._("%(n)s · R$ %(v)s", n=quantidade,
                                       v=_num(valor or 0.0, 2)),
                acao=self._gz_acao_xmlid(
                    "gz_clinica.action_plano_tratamento", dominio)))
        return res

    # ══════════════════════════════════════════════════════════════════
    # Utilidades
    # ══════════════════════════════════════════════════════════════════
    @api.model
    def _gz_utc(self, dia, empresa=None):
        """Meia-noite LOCAL de `dia` (fuso da filial) → texto UTC do banco.

        Texto e não datetime: o domínio vai para o navegador (JSON) na ação
        do cartão.
        """
        fuso = (empresa or self.env.company)._gz_fuso()
        local = fuso.localize(datetime.combine(dia, time.min), is_dst=False)
        return fields.Datetime.to_string(
            local.astimezone(pytz.UTC).replace(tzinfo=None))

    @api.model
    def _gz_dominio_periodo(self, inicio, fim, campo="data_hora"):
        """Domínio de `campo` (Datetime) entre as datas locais, inclusivas."""
        return [(campo, ">=", self._gz_utc(inicio)),
                (campo, "<", self._gz_utc(fim + timedelta(days=1)))]

    @api.model
    def _gz_janela(self, titulo, modelo, dominio, visoes=("list", "form")):
        """Ação de janela com o domínio pronto (o clique do cartão)."""
        return {"type": "ir.actions.act_window", "name": titulo,
                "res_model": modelo, "domain": dominio,
                "views": [[False, visao] for visao in visoes],
                "target": "current", "context": {"create": False}}

    @api.model
    def _gz_acao_xmlid(self, xmlid, dominio):
        """A ação de um relatório/tela existente (com as visões dela), com o
        domínio pronto e sem os filtros padrão — que trocariam o período
        escolhido no painel pelo do filtro."""
        acao = self.env["ir.actions.act_window"]._for_xml_id(xmlid)
        acao["domain"] = dominio
        acao["context"] = {"create": False}
        return acao
