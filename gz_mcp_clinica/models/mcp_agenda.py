# -*- coding: utf-8 -*-
"""Ferramentas MCP da OPERAÇÃO da clínica (26/09/2026).

Até aqui o MCP só alcançava a CONFIGURAÇÃO da clínica: não respondia
"quais horários a Dra. Ana tem na quinta?" nem remarcava um paciente.

A consulta continua fora do acesso genérico — liberar o modelo liberaria
junto a evolução, o CID e o SOAP (o prontuário inteiro). Estas
ferramentas são a porta ESTREITA: mexem em data, profissional e estado,
e devolvem só dados de agenda. Três princípios:

* rodam com o usuário e a empresa da chamada (ACL, regras e papéis
  valem — o núcleo do gz_mcp já fixa os dois);
* NUNCA devolvem conteúdo clínico (queixa, evolução, CID, prescrição,
  alerta clínico da fila);
* agendar, remarcar e cancelar exigem consentimento: avisam o paciente
  (WhatsApp) — e passam pelas MESMAS portas do modelo que a tela usa
  (`create`, `gz_remarcar`, `gz_cancelar`), que registram motivo,
  histórico e cancelam avisos pendentes.

Upgrade clínico, tarefa A4 (12/10/2026): o assistente passa a ser um
CANAL como os outros. Tudo o que ele cria, remarca ou cancela leva
``gz_canal="assistente"`` — antes caía como "recepção" e o relatório por
canal não o enxergava. O fuso é o da empresa do PROFISSIONAL
(`res.company._gz_fuso`, fonte única): era o da empresa ativa da chamada
(ou o do usuário), e a filial de outro fuso recebia a consulta uma hora
fora. Os motivos de cancelamento são os da seleção do campo
(`gz_selecoes.MOTIVOS_CANCELAMENTO`), validados por `gz_cancelar` — havia
uma cópia de quatro códigos aqui. As ferramentas de TERMOS saíram para a
ponte `gz_contratos_clinica_mcp` (D17): este módulo não depende mais do
`gz_contratos_clinica`.

Tarefa F1 (13/10/2026): `clinica_indicadores` passou a ser adaptador de
`gz.clinica.indicadores.gz_calcular`, a fonte do painel. O assistente e a
tela davam números diferentes para a mesma pergunta (taxa de faltas sobre
tudo, "novos" pelo cadastro); agora dão o mesmo.
"""
from datetime import datetime, time

import pytz

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.addons.gz_mcp.models.ai_tool_core import gz_mcp_tool

#: Canal de tudo o que entra pelo assistente (`gz_selecoes.CANAIS`).
CANAL = "assistente"

#: Indicadores de `clinica_indicadores` — códigos de
#: `gz.clinica.indicadores.gz_calcular`, a fonte do painel (F1).
CODIGOS_INDICADORES = ("atendimentos", "faltas_pct", "pacientes_novos")

#: O que cada número da resposta de `clinica_indicadores` quer dizer — vai
#: junto para o assistente não reinterpretar (era o defeito: o mesmo nome,
#: "taxa de faltas", com duas contas diferentes no MCP e no painel).
DEFINICOES_INDICADORES = {
    "agendamentos": "Consultas do período em qualquer situação (inclui "
                    "canceladas e as ainda agendadas).",
    "realizadas": "Consultas finalizadas no período, pela data local do "
                  "atendimento.",
    "taxa_de_faltas": "Faltas ÷ (finalizadas + faltas), em %. Canceladas e "
                      "consultas ainda agendadas ficam fora. null = sem "
                      "finalizada nem falta no período (sem base).",
    "pacientes_novos": "Pacientes cuja PRIMEIRA consulta finalizada na rede "
                       "(qualquer filial) caiu no período, não cadastros "
                       "criados.",
    "indicadores": "Os mesmos números com numerador e denominador, como o "
                   "painel da clínica os calcula.",
}


class AiToolClinicaOperacao(models.Model):
    _inherit = "ai.tool"

    # ── Fuso e formatos ────────────────────────────────────────────────
    def _gzc_fuso(self, empresa=None):
        """Fuso da filial: `res.company._gz_fuso()`, a fonte única.

        `empresa` é a do profissional (ou da consulta); sem ela, a ativa
        da chamada. O fuso do usuário não entra: o assistente e a tela da
        filial têm de falar da mesma hora.
        """
        return (empresa or self.env.company)._gz_fuso()

    def _gzc_local(self, valor, formato="%d/%m/%Y %H:%M", empresa=None):
        if not valor:
            return ""
        return pytz.UTC.localize(valor).astimezone(
            self._gzc_fuso(empresa)).strftime(formato)

    def _gzc_para_utc(self, texto, campo, empresa=None):
        """'AAAA-MM-DD HH:MM' no horário LOCAL da filial → UTC naive."""
        try:
            local = datetime.strptime((texto or "").strip()[:16].replace(
                "T", " "), "%Y-%m-%d %H:%M")
        except ValueError:
            raise UserError(_("%s deve vir como AAAA-MM-DD HH:MM, no horário "
                              "da clínica.") % campo)
        return self._gzc_fuso(empresa).localize(local).astimezone(
            pytz.UTC).replace(tzinfo=None)

    def _gzc_empresa_do_profissional(self, profissional_id):
        """Filial do profissional — a MESMA regra do `create` da consulta
        (`_gz_empresa_do_profissional`): a hora digitada é convertida no
        fuso da filial em que a consulta vai cair.

        `sudo()` só para ler o fuso: se a filial estiver fora das empresas
        da chamada, quem recusa é o `create` (regra de empresa), com a
        mensagem dele — e não a leitura do fuso, com um "acesso negado" a
        `res.company` que não explica nada."""
        empresa_id = self.env["gz.clinica.consulta"]._gz_empresa_do_profissional(
            {"profissional_id": profissional_id})
        return self.env["res.company"].sudo().browse(empresa_id)

    def _gzc_data(self, texto, campo):
        try:
            return fields.Date.from_string((texto or "").strip())
        except Exception:
            raise UserError(_("%s deve vir como AAAA-MM-DD.") % campo)

    def _gzc_rotulo(self, registro, campo):
        valor = registro[campo]
        return dict(registro._fields[campo]._description_selection(
            self.env)).get(valor, valor) if valor else ""

    def _gzc_consultas(self):
        """Consultas com o canal do assistente no contexto: o `create` (e a
        consulta nova da remarcação, D15) nasce com `gz_canal` certo pelo
        padrão do campo (`_default_gz_canal`)."""
        return self.env["gz.clinica.consulta"].with_context(gz_canal=CANAL)

    def _gzc_consulta(self, consulta_id):
        consulta = self._gzc_consultas().browse(int(consulta_id or 0))
        if not consulta_id or not consulta.exists():
            raise UserError(_("Consulta %s não encontrada.") % consulta_id)
        return consulta

    def _gzc_resumo(self, c):
        """Só AGENDA — nada do prontuário. Hora no fuso da filial dela."""
        return {
            "consulta_id": c.id,
            "referencia": c.name,
            "paciente_id": c.paciente_id.id,
            "paciente": c.paciente_id.name,
            "profissional_id": c.profissional_id.id,
            "profissional": c.profissional_id.name,
            "data_hora": self._gzc_local(c.data_hora, empresa=c.company_id),
            "duracao_minutos": c.duracao_minutos,
            "estado": self._gzc_rotulo(c, "estado"),
            "tipo_consulta": c.tipo_consulta_id.display_name or "",
            "tipo_visita": self._gzc_rotulo(c, "tipo_visita"),
            "consultorio": c.consultorio_id.name or "",
            "encaixe": bool(c.is_encaixe),
            "canal": self._gzc_rotulo(c, "gz_canal"),
            "remarcada_de_id": c.gz_remarcada_de_id.id or False,
            "filial": c.company_id.name,
        }

    # ── Leitura ────────────────────────────────────────────────────────
    @gz_mcp_tool("agenda_horarios_livres")
    def _gz_agenda_horarios_livres(self, params):
        """Horários livres de um profissional (ou de todos os de uma
        especialidade) numa data — o MESMO cálculo da recepção.

        A duração da vaga é a da consulta que `agenda_agendar` vai criar:
        a informada → a do serviço → a do serviço padrão do profissional
        (`_gz_duracao_padrao`, o helper único). Era 30 fixo, e o serviço
        de 60 min ganhava vaga de 30 que atropelava a seguinte.
        """
        dia = self._gzc_data(params.get("data"), "data")
        Emp = self.env["hr.employee"]
        if params.get("profissional_id"):
            profissionais = Emp.browse(int(params["profissional_id"])).exists()
        elif params.get("especialidade_id"):
            profissionais = Emp.search([
                ("is_profissional_saude", "=", True),
                ("especialidade_id", "=", int(params["especialidade_id"]))])
        else:
            raise UserError(_("Informe profissional_id ou especialidade_id."))
        if not profissionais:
            raise UserError(_("Nenhum profissional encontrado."))
        servico = self.env["gz.clinica.tipo.consulta"].browse(
            int(params.get("tipo_consulta_id") or 0)).exists()
        Consulta = self.env["gz.clinica.consulta"]
        resultado, duracoes = [], set()
        for prof in profissionais:
            duracao = int(params.get("duracao_minutos") or 0) or \
                Consulta._gz_duracao_padrao(prof, servico)
            duracoes.add(duracao)
            r = prof.gz_horarios_livres(dia, duracao)
            resultado.append({
                "profissional_id": prof.id, "profissional": prof.name,
                "especialidade": prof.especialidade_id.name or "",
                "duracao_minutos": duracao,
                "horarios": [
                    "%s %s" % (dia.strftime("%Y-%m-%d"), s["label"])
                    for s in r["slots"]],
                "motivo": r["motivo"],
            })
        return {"data": dia.strftime("%d/%m/%Y"),
                # Uma só quando todos têm a mesma; senão, a de cada um.
                "duracao_minutos": duracoes.pop() if len(duracoes) == 1
                else None,
                "profissionais": resultado,
                "como_agendar": "Use agenda_agendar com data_hora igual a "
                                "um dos horários (AAAA-MM-DD HH:MM), no "
                                "horário da filial do profissional."}

    @gz_mcp_tool("agenda_consultar")
    def _gz_agenda_consultar(self, params):
        """Agenda de um período, por profissional, paciente ou estado.
        Os dias são os da filial do profissional (ou da chamada)."""
        inicio = self._gzc_data(params.get("data_inicio"), "data_inicio")
        fim = self._gzc_data(params.get("data_fim") or params.get(
            "data_inicio"), "data_fim")
        fuso = self._gzc_fuso(self._gzc_empresa_do_profissional(
            params.get("profissional_id")))
        de = fuso.localize(datetime.combine(inicio, time.min)).astimezone(
            pytz.UTC).replace(tzinfo=None)
        ate = fuso.localize(datetime.combine(fim, time.max)).astimezone(
            pytz.UTC).replace(tzinfo=None)
        dominio = [("data_hora", ">=", de), ("data_hora", "<=", ate)]
        for chave in ("profissional_id", "paciente_id"):
            if params.get(chave):
                dominio.append((chave, "=", int(params[chave])))
        if params.get("estado"):
            dominio.append(("estado", "=", params["estado"]))
        limite = min(int(params.get("limite") or 100), 500)
        consultas = self.env["gz.clinica.consulta"].search(
            dominio, order="data_hora", limit=limite)
        return {"total": len(consultas),
                "consultas": [self._gzc_resumo(c) for c in consultas]}

    @gz_mcp_tool("fila_situacao")
    def _gz_fila_situacao(self, params):
        """Quem está esperando agora, em que etapa e há quanto tempo.
        Sem o alerta clínico do paciente."""
        fila = self.env["gz.clinica.fila"].search(
            [("estado", "!=", "atendido")], order="hora_entrada_fila")
        itens, por_etapa = [], {}
        for f in fila:
            etapa = self._gzc_rotulo(f, "etapa")
            por_etapa[etapa] = por_etapa.get(etapa, 0) + 1
            itens.append({
                "paciente": f.paciente_id.name,
                "etapa": etapa,
                "estado": self._gzc_rotulo(f, "estado"),
                "chegada": self._gzc_local(f.hora_entrada_fila, "%H:%M",
                                           f.company_id),
                "espera_minutos": f.tempo_espera_min,
                "profissional": f.profissional_id.name or "",
                "preferencial": bool(f.is_preferencial),
            })
        maior = max((i["espera_minutos"] or 0 for i in itens), default=0)
        return {"filial": self.env.company.name, "aguardando": len(itens),
                "por_etapa": por_etapa, "maior_espera_minutos": maior,
                "fila": itens}

    @gz_mcp_tool("clinica_indicadores")
    def _gz_clinica_indicadores(self, params):
        """Números da operação num período, SEM dado de prontuário.

        Adaptador de `gz.clinica.indicadores.gz_calcular` (F1, 13/10/2026),
        a fonte do painel: realizadas, taxa de faltas e pacientes novos são
        os MESMOS números da tela. Aqui se calculavam à parte, e diferiam:
        a taxa dividia as faltas por TODAS as consultas (canceladas e
        futuras subestimavam a falta) e "novo" era cadastro criado no
        período, não primeira consulta finalizada na rede.

        Empresas = as da chamada (o núcleo do gz_mcp fixa uma); usuário = o
        do token, com as regras de acesso dele — o médico vê só os
        próprios números, como no painel. A distribuição por situação e
        por profissional é contagem crua, no mesmo período e nas mesmas
        empresas do cálculo (`_gz_dominio_periodo` do painel: dias locais
        da filial ativa).
        """
        inicio = self._gzc_data(params.get("data_inicio"), "data_inicio")
        fim = self._gzc_data(params.get("data_fim"), "data_fim")
        empresas = self.env.companies
        Indicadores = self.env["gz.clinica.indicadores"]
        numeros = Indicadores.gz_calcular(
            list(CODIGOS_INDICADORES), inicio, fim, empresas.ids)
        Consulta = self.env["gz.clinica.consulta"]
        rotulos = dict(Consulta._fields["estado"]._description_selection(
            self.env))
        grupos = Consulta._read_group(
            [("company_id", "in", empresas.ids)]
            + Indicadores._gz_dominio_periodo(inicio, fim),
            ["profissional_id", "estado"], ["__count"])
        por_situacao, por_profissional = {}, {}
        for prof, estado, n in grupos:
            rotulo = rotulos.get(estado, estado)
            por_situacao[rotulo] = por_situacao.get(rotulo, 0) + n
            por_profissional.setdefault(prof.name or "—", {})[rotulo] = n
        return {
            "periodo": "%s a %s" % (inicio.strftime("%d/%m/%Y"),
                                     fim.strftime("%d/%m/%Y")),
            "filial": self.env.company.name,
            "agendamentos": sum(por_situacao.values()),
            "por_situacao": por_situacao,
            "realizadas": numeros["atendimentos"]["valor"],
            "taxa_de_faltas": numeros["faltas_pct"]["valor"],
            "por_profissional": por_profissional,
            "pacientes_novos": numeros["pacientes_novos"]["valor"],
            "indicadores": numeros,
            "definicoes": dict(DEFINICOES_INDICADORES),
        }

    @gz_mcp_tool("convenio_situacao_paciente")
    def _gz_convenio_situacao_paciente(self, params):
        """Vínculos do paciente com convênios: plano, titularidade,
        carteirinha e situação — o que a recepção confere no balcão."""
        paciente = self.env["res.partner"].browse(
            int(params.get("paciente_id") or 0)).exists()
        if not paciente:
            raise UserError(_("Paciente não encontrado."))
        Vinculo = self.env["gz.clinica.paciente.convenio"].with_context(
            active_test=False)
        vinculos = Vinculo.search([("paciente_id", "=", paciente.id)])
        return {"paciente": paciente.name, "vinculos": [{
            "vinculo_id": v.id,
            "convenio": v.convenio_id.name or "",
            "plano": v.plano_id.name if "plano_id" in v._fields else "",
            "carteirinha": v.numero_identificacao or "",
            "titularidade": self._gzc_rotulo(v, "tipo_titularidade"),
            "titular": v.titular_id.name or "",
            "situacao": self._gzc_rotulo(v, "gz_situacao")
            if "gz_situacao" in v._fields else "",
            "ativo": bool(v.ativo),
            "adesao": v.data_adesao and v.data_adesao.strftime("%d/%m/%Y") or "",
            "validade": v.data_validade and v.data_validade.strftime(
                "%d/%m/%Y") or "",
        } for v in vinculos]}

    # ── Escrita (com consentimento) ────────────────────────────────────
    @gz_mcp_tool("agenda_agendar")
    def _gz_agenda_agendar(self, params):
        """Cria a consulta como qualquer porta de entrada: o modelo completa
        serviço (o padrão do profissional), duração (a do serviço), filial
        (a do profissional) e convênio. Daqui só vai o que foi informado —
        forçar 30 min, ou a filial ativa da chamada, desfazia essas regras."""
        faltando = [c for c in ("paciente_id", "profissional_id", "data_hora")
                    if not params.get(c)]
        if faltando:
            raise UserError(_("Faltam: %s. Descubra o horário com "
                              "agenda_horarios_livres.") % ", ".join(faltando))
        Consulta = self._gzc_consultas()
        tipo = params.get("tipo_visita") or "consulta"
        tipos = Consulta._fields["tipo_visita"].get_values(self.env)
        if tipo not in tipos:
            raise UserError(_("tipo_visita deve ser um destes: %s.")
                            % ", ".join(tipos))
        profissional_id = int(params["profissional_id"])
        vals = {
            "paciente_id": int(params["paciente_id"]),
            "profissional_id": profissional_id,
            "data_hora": self._gzc_para_utc(
                params["data_hora"], "data_hora",
                self._gzc_empresa_do_profissional(profissional_id)),
            "tipo_visita": tipo,
        }
        for campo in ("tipo_consulta_id", "duracao_minutos", "consultorio_id"):
            if params.get(campo):
                vals[campo] = int(params[campo])
        if (params.get("encaixe_motivo") or "").strip():
            vals.update(is_encaixe=True,
                        encaixe_motivo=params["encaixe_motivo"].strip())
        consulta = Consulta.create(vals)
        return {"sucesso": True, "consulta": self._gzc_resumo(consulta)}

    @gz_mcp_tool("agenda_remarcar")
    def _gz_agenda_remarcar(self, params):
        """`gz_remarcar`, a porta da tela e do app. Devolve a consulta
        AGENDADA: a própria, ou a NOVA quando a origem é falta ou
        cancelada (D15) — que continua no histórico, contando."""
        consulta = self._gzc_consulta(params.get("consulta_id"))
        motivo = (params.get("motivo") or "").strip()
        if not motivo:
            raise UserError(_("Informe o motivo da remarcação — ele fica no "
                              "histórico da consulta."))
        nova = self._gzc_para_utc(params.get("nova_data_hora"),
                                  "nova_data_hora", consulta.company_id)
        encaixe = (params.get("encaixe_motivo") or "").strip()
        if encaixe and consulta.estado == "agendada":
            consulta.write({"is_encaixe": True, "encaixe_motivo": encaixe})
        elif encaixe:
            # A remarcação cria outra consulta: o encaixe é DELA (padrão da
            # criação). Gravar na falta/cancelada reescreveria o histórico.
            consulta = consulta.with_context(default_is_encaixe=True,
                                             default_encaixe_motivo=encaixe)
        antes = self._gzc_local(consulta.data_hora, empresa=consulta.company_id)
        agendada = consulta.gz_remarcar(nova, observacao=motivo)
        return {"sucesso": True, "antes": antes,
                "consulta": self._gzc_resumo(agendada)}

    @gz_mcp_tool("agenda_cancelar")
    def _gz_agenda_cancelar(self, params):
        """`gz_cancelar`, a porta única: valida o motivo (os da seleção do
        campo, mais os 4 códigos antigos), deduz quem cancelou e grava o
        canal "assistente"."""
        consulta = self._gzc_consulta(params.get("consulta_id"))
        consulta.gz_cancelar(params.get("motivo"),
                             observacao=params.get("observacao"),
                             canal=CANAL, quem=params.get("quem") or None)
        return {"sucesso": True, "consulta": self._gzc_resumo(consulta),
                "cancelamento": {
                    "motivo": self._gzc_rotulo(consulta, "gz_cancelamento_motivo"),
                    "quem": self._gzc_rotulo(consulta, "gz_cancelamento_quem"),
                }}
