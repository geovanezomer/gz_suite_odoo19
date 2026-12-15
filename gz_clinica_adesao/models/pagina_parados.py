# -*- coding: utf-8 -*-
"""Aba "Contratos parados" da página dos termos da unidade (PAR1, entrega 1710a, 17/10/2026).

Pedido do dono: ao lado dos contratos assinados, quem começou e parou antes de assinar — numa
linha, com "Reenviar link" e o botão do WhatsApp do cliente; a mensagem do WhatsApp, por unidade,
nas Definições.

A página (`/gz/termos/painel`) é do `gz_contratos_clinica`, que não conhece o autoatendimento: ela
chama os quatro ganchos de `gz.termo.link` (`_gz_parados_disponivel`, `_gz_parados_pagina`,
`_gz_parados_reenviar`, `_gz_parados_whatsapp`) e este arquivo os implementa. Sempre DEPOIS de o
controller validar o link da sessão, em `sudo` e pela unidade DO LINK (nunca pelas empresas da
sessão).

**Quem aparece** (`_gz_parado_situacao`): pedido da unidade, não encerrado, que ainda não assinou
tudo — "Preenchendo" (confirmou o celular e parou no meio: `identificada`), "Falta assinar"
(`aguardando_assinatura`, ou na conferência com termo ainda a assinar), "Termo recusado" e "Termo
vencido" (`termo_alerta`). Fora: aguardando o código (não confirmou nada), na conferência com
tudo assinado, aprovado, encerrado. Unidade = a do pedido (`company_id`, a filial que atende o
convênio); sem ela, a do site — a mesma regra de `_gz_empresa()`, sem o "empresa ativa" (que, na
página pública, não diz nada).

**Data de entrada** = `identificada_em` (quando a pessoa confirmou o celular, ou abriu o convite):
é quando o pedido passa a ser de alguém; a criação (`create_date`) é do pedido do código, que
pode nem ter sido confirmado. Sem o carimbo (pedido antigo), vale a criação.

**Reenviar link** (`_gz_parados_reenviar`): sempre pela FILA (`_gz_avisar`), com o texto e o
rodapé da unidade — nunca envio direto. O momento é o que já existe para a etapa: parou no meio →
`retomada_cadastro`/`retomada_inclusao` (captação, como o lembrete automático: respeita o SAIR);
falta assinar → `assinar` (link pessoal); termo recusado/vencido → `termo_recusado`/`termo_vencido`
(o link para pedir termo novo). Trava de 12 h por pedido (`parado_reenvio_em`, gravado com a linha
do pedido travada: dois cliques ao mesmo tempo não mandam duas mensagens), nota no chatter.

**Link de várias unidades** (PAR2, entrega 1710b): "a unidade do link" virou "uma das unidades do
link" — na lista, no contador, no reenvio e no WhatsApp; o seletor "Unidade" da página filtra a
lista e o contador (`unidade`). A mensagem do WhatsApp e o rodapé do reenvio continuam sendo da
unidade DO PEDIDO. Quem é parado agora vai inteiro no domínio (`_gz_parado_dominio`, o mesmo
critério de `_gz_parado_situacao`), com página e total pelo banco (`search_count`) — antes, um teto
silencioso de 2000 candidatos lidos e filtrados em Python (achado P3 da auditoria da par1).

**Onda c1** (auditoria funcional de 17/10/2026): a aba abre com TODOS os parados, do mais antigo
para o mais novo (M2: os de 40, 65 e 95 dias sumiam no padrão de 30 dias — e o parado antigo é o
que mais precisa de alguém); o período é filtro opcional. Os dois botões usam o MESMO número das
mensagens do pedido (`_gz_destino_whatsapp`: o celular confirmado; sem ele, o do cadastro — M3: o
pedido do convite não grava celular, e o convite chegou justamente nesse número); telefone fixo
desabilita os dois com "ligue para a família" (B5). A mensagem da unidade é lida uma vez por
unidade e momento, não por linha (B8); página além do fim vai para a última (Q2).

**FD1** (entrega 1710d, pedido do dono de 17/10/2026: "funcionando como uma extensão do CRM"): a
lista são os pedidos parados (o critério de sempre, `_gz_parado_dominio`) MAIS os leads do CRM
antes da assinatura que não são de pedido nenhum (`pagina_parados_crm.py`), do mais antigo para o
mais novo pela data de entrada, misturados. A "Situação" é o estágio do CRM (o do pedido é o que o
CRM mostra quando sincronizado: `_gz_crm_estagio(_gz_crm_etapa())`); acima da tabela, a faixa do
gargalo conta cada estágio e filtra a lista (`estagio`). Total pelo banco (`search_count` de cada
modelo); para a página, só as chaves (data de entrada, modelo, id) dos dois conjuntos, sem teto,
ordenadas e fatiadas — os detalhes são lidos só para a página.
"""
import re
from datetime import timedelta
from urllib.parse import quote

import pytz

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from odoo.addons.whatsapp_mkt.models.wl_conexao import telefone_fixo

from .adesao import TERMO_FORA
from .higiene import nome_seguro, primeiro_nome_seguro
from .edicao import ESTADOS_ABERTOS
from .mensagens import FINALIDADE_PROCESSO, MOMENTOS, _ENTRE_CHAVES, gz_adesao_formatar

#: no máximo 1 reenvio pela página por pedido a cada 12 horas
REENVIO_PAGINA_HORAS = 12
#: a ordem da aba (onda c1, M2): do mais ANTIGO (data de entrada) para o mais novo — quem está
#: parado há mais tempo primeiro; sem a data de entrada (pedido de antes do carimbo, o mais velho),
#: no começo, pela criação
ORDEM_PARADOS = "identificada_em asc nulls first, create_date asc, id asc"
SITUACOES_PARADO = {
    "preenchendo": "Preenchendo",
    "falta_assinar": "Falta assinar",
    "termo_recusado": "Termo recusado",
    "termo_vencido": "Termo vencido",
    # FM2 (2110a): assinou e as fotos ainda não chegaram (o termo vale; falta só o documento)
    "aguardando_documentos": "Assinado — aguardando documentos",
    "documentos_na_recepcao": "Assinado — vai levar na recepção",
}
#: FD1: o que vai embaixo do estágio, na "Situação" — só quando acrescenta ("Falta assinar" e
#: "Preenchendo" só repetiriam o estágio)
DETALHE_DO_ESTAGIO = {"termo_recusado": "Termo recusado", "termo_vencido": "Termo vencido",
                      "documentos_na_recepcao": "Vai levar os documentos na recepção"}
#: FD1: as etapas do funil em que um pedido PARADO pode estar (`_gz_crm_etapa`)
ETAPAS_PARADAS = ("celular", "dados", "documentos", "assinatura", "assinado_docs")
#: variáveis da mensagem do botão WhatsApp (nunca CPF, telefone, UC ou dado de saúde)
VARIAVEIS_WHATSAPP_PARADOS = ("nome", "unidade")
#: neutro: serve ao cadastro novo e ao pedido de inclusão de dependente (PAR2; até a 19.0.5.9.0
#: dizia "concluir o seu cadastro" também para a inclusão — a migração da 19.0.5.10.0 troca o
#: texto só onde ainda era o padrão antigo)
TEXTO_WHATSAPP_PARADOS = ("Olá {nome}, aqui é da {unidade}. Estou aqui para ajudar você a "
                          "concluir o seu pedido.")


def _variavel_desconhecida(env, texto, variaveis):
    """Recusa (ValidationError) o texto da mensagem do WhatsApp da página que usa uma variável fora
    de `variaveis` — como nas Mensagens ao associado (a dos parados e, FG1, a dos assinados)."""
    for nome in _ENTRE_CHAVES.findall(texto or ""):
        if nome not in variaveis:
            raise ValidationError(env._(
                "Este texto usa {%(x)s}, que não existe nesta mensagem. Variáveis "
                "válidas: %(v)s.", x=nome, v=", ".join("{%s}" % v for v in variaveis)))


def _texto_whatsapp(texto):
    """O texto do WhatsApp da página já formatado, sem as sobras de uma variável vazia: "Olá , aqui…"
    → "Olá, aqui…"; "Oi, {nome}!" → "Oi!" (não "Oi,!" — FD2, D1-B6)."""
    texto = re.sub(r"[ \t]+([,.!?;:])", r"\1", re.sub(r"[ \t]{2,}", " ", texto))
    return re.sub(r",([!?.;:])", r"\1", texto).strip()


def _cpf_completo(texto):
    """11 dígitos, só com pontuação de CPF (a regra da busca da página)."""
    texto = (texto or "").strip()
    return bool(texto) and len(re.sub(r"\D", "", texto)) == 11 and bool(
        re.fullmatch(r"[\d.\-\s/]+", texto))


class ResCompanyParados(models.Model):
    _inherit = "res.company"

    gz_adesao_whatsapp_parados_texto = fields.Text(
        "Mensagem do WhatsApp (contratos parados)",
        default=TEXTO_WHATSAPP_PARADOS,
        help="O texto que já vem escrito quando a recepção toca em \"WhatsApp\" na aba "
             "\"Contratos parados\" da página dos termos desta unidade. Variáveis: {nome} "
             "(primeiro nome do titular) e {unidade} (o nome da unidade para o associado). Em "
             "branco: o texto padrão.")

    @api.constrains("gz_adesao_whatsapp_parados_texto")
    def _check_gz_adesao_whatsapp_parados_texto(self):
        """Variável desconhecida é recusada ao salvar, como nas Mensagens ao associado."""
        for empresa in self:
            _variavel_desconhecida(self.env, empresa.gz_adesao_whatsapp_parados_texto,
                                   VARIAVEIS_WHATSAPP_PARADOS)

    def _gz_adesao_whatsapp_parados(self, pedido):
        """O texto do WhatsApp da aba dos parados para `pedido`, nesta unidade."""
        self.ensure_one()
        registro = pedido.sudo()
        return self._gz_adesao_whatsapp_parados_nome(
            primeiro_nome_seguro(registro.t_nome or registro.titular_id.name))

    def _gz_adesao_whatsapp_parados_nome(self, nome):
        """O texto do WhatsApp da aba dos parados nesta unidade, com {nome} = `nome` (o primeiro
        nome do titular do pedido ou, FD1, do contato do lead do CRM)."""
        self.ensure_one()
        # Sem nome: "Olá , aqui…" → "Olá, aqui…"; "Oi, {nome}!" → "Oi!" (FD2, D1-B6).
        return _texto_whatsapp(gz_adesao_formatar(
            (self.gz_adesao_whatsapp_parados_texto or "").strip() or TEXTO_WHATSAPP_PARADOS,
            {"nome": nome or "", "unidade": self._gz_adesao_nome_unidade()}))


class ResConfigSettingsParados(models.TransientModel):
    _inherit = "res.config.settings"

    gz_adesao_whatsapp_parados_texto = fields.Text(
        related="company_id.gz_adesao_whatsapp_parados_texto", readonly=False)


class GzClinicaAdesaoParado(models.Model):
    _inherit = "gz.clinica.adesao"

    parado_reenvio_em = fields.Datetime(
        "Link reenviado pela página em", readonly=True, copy=False,
        help="Quando a recepção reenviou o link deste pedido pela aba \"Contratos parados\" da "
             "página dos termos. Um reenvio a cada 12 horas, no máximo.")

    def _gz_parado_situacao(self):
        """A situação na aba dos parados, ou False quando o pedido não é "parado"."""
        self.ensure_one()
        registro = self.sudo()
        if registro.estado == "identificada":
            return "preenchendo"
        if registro.estado not in ESTADOS_ABERTOS:
            return False
        if registro.termo_alerta in ("recusado", "vencido"):
            return "termo_%s" % registro.termo_alerta
        if registro.estado == "aguardando_assinatura" or registro._gz_termos_a_assinar():
            return "falta_assinar"
        if registro.estado == "pendente" and registro._gz_crm_falta_documento():
            # FM2: assinou primeiro; as fotos ainda não chegaram
            return "documentos_na_recepcao" if registro.docs_escolha == "recepcao" \
                else "aguardando_documentos"
        return False                       # na conferência, com tudo assinado e os documentos

    @api.model
    def _gz_parado_dominio(self):
        """O MESMO critério de `_gz_parado_situacao`, em domínio (PAR2, achado P3): a aba filtra e
        conta no banco, sem ler candidatos e filtrar em Python. "Termo a assinar" =
        `_gz_termos_a_assinar` (o principal ou um complementar fora de TERMO_FORA e não
        assinado)."""
        a_assinar = [("estado", "not in", TERMO_FORA + ("assinado",))]
        parado = [
            "|", ("estado", "=", "identificada"),
            "&", ("estado", "in", ESTADOS_ABERTOS),
            "|", "|", "|", ("termo_alerta", "in", ("recusado", "vencido")),
            ("estado", "=", "aguardando_assinatura"),
            ("contrato_id", "any", a_assinar),
            ("termo_ids", "any", a_assinar),
        ]
        # FM2 (2110a): o cadastro assinado que espera os documentos também é "parado".
        documentos = Domain("estado", "=", "pendente") & self._gz_crm_dominio_falta_documento()
        return list(Domain(parado) | documentos)

    def _gz_parado_unidade(self):
        """A unidade do pedido na aba: a do pedido; sem ela, a do site (a regra de
        `_gz_empresa()` sem o "empresa ativa", que na página pública não diz nada)."""
        self.ensure_one()
        registro = self.sudo()
        return registro.company_id or registro.website_id.company_id

    def _gz_parado_momento(self):
        """O momento da fila que leva ao cliente o link certo para a etapa."""
        self.ensure_one()
        situacao = self._gz_parado_situacao()
        if situacao == "preenchendo":
            return "retomada_cadastro" if self.tipo == "cadastro" else "retomada_inclusao"
        if situacao in ("termo_recusado", "termo_vencido"):
            return situacao
        if situacao in ("aguardando_documentos", "documentos_na_recepcao"):
            return "documentos_faltam"          # FM2: o link para mandar os documentos
        return "assinar"

    def _gz_parado_movimentacao(self):
        """A última mudança do processo: confirmou, enviou, alterou, voltou à conferência (termo
        recusado/vencido) ou pediu o reenvio. `write_date` não serve: as rotinas gravam no pedido
        (lembretes, avisos) sem que nada tenha andado."""
        self.ensure_one()
        registro = self.sudo()
        carimbos = [registro.identificada_em, registro.primeiro_envio_em, registro.enviada_em,
                    registro.alterada_em, registro.reenvio_assinatura_em]
        carimbos = [c for c in carimbos if c]
        return max(carimbos) if carimbos else registro.create_date

    def _gz_parado_numero(self):
        """(número para o WhatsApp com 55, "") ou (False, motivo): o número dos DOIS botões da aba —
        o MESMO destino das mensagens do pedido (`_gz_destino_whatsapp`: o celular confirmado;
        sem ele, o do cadastro do titular, onde o convite chegou). Telefone fixo não serve: não
        tem WhatsApp (onda c1, B5)."""
        self.ensure_one()
        numero = self.env["wl.lead"].normalize_phone(self.sudo()._gz_destino_whatsapp() or "")
        if not numero or len(numero) < 12:
            return False, self.env._("Sem celular no pedido nem no cadastro: ligue para a família.")
        if telefone_fixo(numero):
            return False, self.env._("Telefone fixo, sem WhatsApp: ligue para a família.")
        return numero, ""

    def _gz_parado_reenvio_estado(self, agora=None, optout=False, numero=None, mensagens=None):
        """{"pode": bool, "motivo": str}: o "Reenviar link" desta linha.

        `numero`: o (número, motivo) de `_gz_parado_numero`, se já calculado. `mensagens`: um
        dicionário que a página passa para ler a configuração de cada (unidade, momento) UMA vez
        (onda c1, B8) — sem ele, lê na hora."""
        self.ensure_one()
        registro = self.sudo()
        agora = agora or fields.Datetime.now()
        empresa = registro._gz_empresa()
        momento = registro._gz_parado_momento()
        _numero, sem_numero = numero if numero is not None else registro._gz_parado_numero()
        mensagens = {} if mensagens is None else mensagens
        if (empresa.id, momento) not in mensagens:
            mensagens[(empresa.id, momento)] = empresa._gz_adesao_mensagem(momento)
        if sem_numero:
            # O reenvio sai pela fila para o mesmo número (onda c1, M3): sem ele, ou fixo, ligar.
            motivo = sem_numero
        elif momento == "retomada_inclusao" and not registro.titular_vinculo_id.ativo:
            motivo = self.env._("O convênio do titular não está ativo: fale com a família.")
        elif MOMENTOS[momento]["finalidade"] != FINALIDADE_PROCESSO and optout:
            motivo = self.env._("Pediu para sair do WhatsApp: o lembrete de quem parou no meio "
                                "não sai. Use o botão WhatsApp.")
        elif not mensagens[(empresa.id, momento)]["ativo"]:
            motivo = self.env._("A mensagem \"%s\" está desligada nesta unidade (Mensagens ao "
                                "associado).", MOMENTOS[momento]["rotulo"])
        elif registro.parado_reenvio_em and registro.parado_reenvio_em > agora - timedelta(
                hours=REENVIO_PAGINA_HORAS):
            libera = registro.parado_reenvio_em + timedelta(hours=REENVIO_PAGINA_HORAS)
            motivo = self.env._(
                "O link deste pedido já foi reenviado em %(quando)s. Novo reenvio a partir de "
                "%(libera)s (no máximo 1 a cada 12 horas).",
                quando=registro._gz_hora_local(registro.parado_reenvio_em, "%d/%m às %H:%M"),
                libera=registro._gz_hora_local(libera, "%d/%m às %H:%M"))
        else:
            return {"pode": True, "motivo": ""}
        return {"pode": False, "motivo": motivo}


class GzTermoLinkParados(models.Model):
    """Os ganchos da página dos termos (`gz_contratos_clinica/models/termo_link.py`)."""
    _inherit = "gz.termo.link"

    def _gz_parados_disponivel(self):
        return True

    @api.model
    def _gz_rotulo_unidade(self, empresa):
        """Na página, a unidade com o nome que o associado conhece (Definições › nome da
        unidade); em branco, o nome da empresa."""
        if not empresa:
            return super()._gz_rotulo_unidade(empresa)
        return empresa._gz_adesao_nome_unidade()

    # ── quem é parado destas unidades ───────────────────────────────────
    def _gz_parados_dominio(self, busca=None, de=None, ate=None, unidade=None):
        """Os pedidos parados deste link: de uma das unidades do link (`unidade`: só a do
        seletor), parados (`_gz_parado_dominio`), entrada no período, busca."""
        self.ensure_one()
        empresas = self._gz_ids_unidades(unidade)
        dominio = [
            "|", ("company_id", "in", empresas),
            "&", ("company_id", "=", False), ("website_id.company_id", "in", empresas),
        ] + self.env["gz.clinica.adesao"]._gz_parado_dominio()
        for dia, operador in ((de, ">="), (ate and ate + timedelta(days=1), "<")):
            if not dia:
                continue
            limite = self._gz_inicio_do_dia_utc(dia)
            dominio += ["|", ("identificada_em", operador, limite),
                        "&", ("identificada_em", "=", False), ("create_date", operador, limite)]
        texto = (busca or "").strip()[:100]
        if texto:
            partes = [[("name", "ilike", texto)]]
            digitos = re.sub(r"\D", "", texto)
            if _cpf_completo(texto):
                formas = [digitos, "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9],
                                                     digitos[9:])]
                partes += [[("cpf", "in", formas)], [("titular_id.vat", "in", formas)],
                           [("dependente_ids", "any", [("cpf", "in", formas),
                                                       ("situacao", "!=", "removido")])]]
            elif sum(1 for letra in texto if letra.isalpha()) >= 3:
                partes += [[("t_nome", "ilike", texto)], [("titular_id.name", "ilike", texto)],
                           [("dependente_ids", "any", [("nome", "ilike", texto),
                                                       ("situacao", "!=", "removido")])]]
            dominio += ["|"] * (len(partes) - 1) + [termo for parte in partes for termo in parte]
        return dominio

    def _gz_parado(self, registro_id):
        """O pedido `registro_id`, se é parado de uma unidade DESTE link; senão vazio (o
        controller dá 404). O seletor da página não entra: o link dá todas as unidades dele."""
        self.ensure_one()
        if not isinstance(registro_id, int):
            return self.env["gz.clinica.adesao"].sudo()
        pedido = self.env["gz.clinica.adesao"].sudo().search(
            self._gz_parados_dominio() + [("id", "=", registro_id)], limit=1)
        return pedido if pedido and pedido._gz_parado_situacao() else pedido.browse()

    @api.model
    def _gz_numeros_optout(self, numeros):
        """Os números (normalizados) que pediram para sair (SAIR/PARAR), numa consulta só."""
        numeros = [n for n in numeros if n]
        if not numeros:
            return set()
        return set(self.env["wl.consent"].sudo().search(
            [("phone", "in", numeros), ("state", "=", "opted_out")]).mapped("phone"))

    @api.model
    def _gz_numero_whatsapp(self, pedido):
        """O número do cliente para o wa.me (com 55), ou False — o mesmo destino das mensagens do
        pedido (`gz.clinica.adesao._gz_parado_numero`); telefone fixo também é False."""
        return pedido.sudo()._gz_parado_numero()[0]

    # ── os ganchos ──────────────────────────────────────────────────────
    def _gz_parados_pagina(self, busca=None, de=None, ate=None, pagina=1, por_pagina=50,
                           unidade=None, estagio=None):
        self.ensure_one()
        Adesao = self.env["gz.clinica.adesao"].sudo()
        Lead = self.env["crm.lead"].sudo()
        dom_pedidos = Domain(self._gz_parados_dominio(busca=busca, de=de, ate=ate, unidade=unidade))
        dom_leads = self._gz_leads_dominio(busca=busca, de=de, ate=ate, unidade=unidade)
        total_geral = Adesao.search_count(dom_pedidos) + Lead.search_count(dom_leads)
        cpf = _cpf_completo(busca)
        por_pagina = max(por_pagina or 0, 0)
        if not por_pagina:
            # Só o total (o contador da aba, na dos assinados): `search(limit=0)` traria TUDO.
            return {"linhas": [], "total": total_geral, "total_geral": total_geral,
                    "tem_mais": False, "cpf": cpf, "pagina": 1, "estagios": [], "estagio": 0}
        faixa, estagio_da_etapa = self._gz_parados_faixa(dom_pedidos, dom_leads)
        escolhido = estagio if isinstance(estagio, int) and any(
            etapa["id"] == estagio for etapa in faixa) else 0
        total = total_geral
        if escolhido:
            # O filtro da faixa só restringe (estágio que não é da faixa já virou "todos").
            etapas = Adesao._gz_crm_etapa_dominios()
            dom_pedidos &= Domain.OR([etapas[etapa] for etapa, estagio_etapa in
                                      estagio_da_etapa.items() if estagio_etapa.id == escolhido])
            dom_leads &= Domain("stage_id", "=", escolhido)
            total = Adesao.search_count(dom_pedidos) + Lead.search_count(dom_leads)
        pagina = max(pagina or 1, 1)
        # Além do fim (`?p=` enorme ou velho): a ÚLTIMA página (onda c1, Q2).
        pagina = min(pagina, max(-(-total // por_pagina), 1))
        inicio = (pagina - 1) * por_pagina
        # As chaves dos dois conjuntos (sem teto: o achado P3 proibiu o teto silencioso), em
        # ordem de entrada — do mais antigo para o mais novo, pedidos e leads misturados.
        chaves = [(pedido["identificada_em"] or pedido["create_date"], 0, pedido["id"])
                  for pedido in Adesao.search_read(dom_pedidos, ["identificada_em", "create_date"])]
        chaves += [(lead["create_date"], 1, lead["id"])
                   for lead in Lead.search_read(dom_leads, ["create_date"])]
        chaves.sort()
        trecho = chaves[inicio:inicio + por_pagina]
        linhas = self._gz_parados_linhas(
            Adesao.browse([i for _d, modelo, i in trecho if modelo == 0]),
            Lead.browse([i for _d, modelo, i in trecho if modelo == 1]),
            estagio_da_etapa=estagio_da_etapa)
        return {"linhas": [linhas[(modelo, i)] for _d, modelo, i in trecho], "total": total,
                "total_geral": total_geral, "tem_mais": total > inicio + len(trecho), "cpf": cpf,
                "pagina": pagina, "estagios": faixa, "estagio": escolhido}

    def _gz_parados_faixa(self, dom_pedidos, dom_leads):
        """A faixa do gargalo: ([{"id", "nome", "cor", "total"}] na ordem do funil, {etapa:
        estágio}). Todos os estágios antes da assinatura (`_gz_crm_estagios_pre_assinatura`),
        mesmo vazios; um pedido conta no estágio que o CRM mostra para a etapa dele. Contagem pelo
        banco: uma por etapa de pedido parado e uma agrupada para os leads."""
        Adesao = self.env["gz.clinica.adesao"].sudo()
        estagios = Adesao._gz_crm_estagios_pre_assinatura()
        etapas = Adesao._gz_crm_etapa_dominios()
        contagem = {}
        estagio_da_etapa = {}
        for etapa in ETAPAS_PARADAS:
            estagio = Adesao._gz_crm_estagio(etapa)
            if not estagio:
                continue
            estagio_da_etapa[etapa] = estagio
            quantos = Adesao.search_count(dom_pedidos & etapas[etapa])
            contagem[estagio.id] = contagem.get(estagio.id, 0) + quantos
        if not Domain(dom_leads).is_false():
            for estagio, quantos in self.env["crm.lead"].sudo()._read_group(
                    dom_leads, ["stage_id"], ["__count"]):
                contagem[estagio.id] = contagem.get(estagio.id, 0) + quantos
        # Um estágio de etapa de pedido fora da lista (o dono reordenou o funil) entra quando tem
        # alguém: ninguém some da conta.
        extras = self.env["crm.stage"].sudo().browse(
            [estagio.id for estagio in estagio_da_etapa.values()
             if estagio not in estagios and contagem.get(estagio.id)])
        ordem = self.env["crm.stage"].sudo().search([("id", "in", (estagios | extras).ids)])
        faixa = [{"id": estagio.id, "nome": estagio.name or "", "cor": estagio.color or 0,
                  "total": contagem.get(estagio.id, 0)} for estagio in ordem]
        return faixa, estagio_da_etapa

    def _gz_parados_linhas(self, pedidos, leads, estagio_da_etapa=None):
        """{(0, id do pedido) | (1, id do lead): linha} — as linhas da aba para estes pedidos e
        leads (a página, ou a linha do painel das notas). Tudo o que é por linha sai de leituras
        em lote: números e opt-out, mensagem de cada (unidade, momento), etapa dos pedidos (pelo
        domínio, sem ler as fotos) e anotações (uma consulta agrupada)."""
        Adesao = self.env["gz.clinica.adesao"].sudo()
        if estagio_da_etapa is None:
            estagio_da_etapa = {etapa: estagio for etapa in ETAPAS_PARADAS
                                for estagio in [Adesao._gz_crm_estagio(etapa)] if estagio}
        etapas = Adesao._gz_crm_etapa_dominios()
        estagio_do_pedido = {}
        if pedidos:
            for etapa, estagio in estagio_da_etapa.items():
                for pedido_id in Adesao.search(etapas[etapa] & Domain("id", "in", pedidos.ids)).ids:
                    estagio_do_pedido[pedido_id] = estagio
        numeros = {pedido.id: pedido._gz_parado_numero() for pedido in pedidos}
        numeros_lead = {lead.id: self._gz_lead_numero(lead) for lead in leads}
        optout = self._gz_numeros_optout([numero for numero, _m in numeros.values()]
                                         + [numero for numero, _m in numeros_lead.values()])
        anotacoes = self._gz_anotacoes(pedidos, leads)
        agora = fields.Datetime.now()
        rotulos = {}
        mensagens = {}

        def rotulo(empresa):
            if empresa.id not in rotulos:
                rotulos[empresa.id] = self._gz_rotulo_unidade(empresa)
            return rotulos[empresa.id]

        linhas = {}
        for pedido in pedidos:
            situacao = pedido._gz_parado_situacao()
            numero, sem_numero = numeros[pedido.id]
            saiu = bool(numero) and numero in optout
            empresa = pedido._gz_parado_unidade()
            dependentes = sorted(pedido.dependente_ids.filtered(
                lambda l: l.situacao != "removido").mapped("nome"))
            lead = pedido.lead_id
            n_pedido, nota_pedido = anotacoes.get(("gz.clinica.adesao", pedido.id), (0, None))
            n_lead, nota_lead = anotacoes.get(("crm.lead", lead.id), (0, None)) if lead \
                else (0, None)
            movimento = max(d for d in (pedido._gz_parado_movimentacao(), nota_pedido, nota_lead)
                            if d)
            estagio = estagio_do_pedido.get(pedido.id)
            # "Há N dias neste estágio": o do lead quando ele está no estágio que o pedido indica;
            # senão (sem lead, ou fora de compasso), a última movimentação do pedido.
            desde = lead.date_last_stage_update if estagio and lead and \
                lead.stage_id == estagio and lead.date_last_stage_update else \
                pedido._gz_parado_movimentacao()
            # FD2 (D1-3): o nome pela máscara (sem corte) — na linha, no rótulo e no painel.
            nome = nome_seguro(pedido.t_nome or pedido.titular_id.name)
            linhas[(0, pedido.id)] = {
                "id": pedido.id,
                "ref": "p%s" % pedido.id,
                "lead": False,
                "entrada": self._gz_data_local(pedido.identificada_em or pedido.create_date,
                                               empresa=empresa),
                "unidade": rotulo(empresa),
                "titular": nome or self.env._("(nome ainda não informado)"),
                "primeiro_nome": primeiro_nome_seguro(nome),
                "pedido": pedido.name or "",
                "tipo": pedido._gz_rotulo_tipo(),
                "dependentes": dependentes[:3],
                "mais": max(len(dependentes) - 3, 0),
                "movimentacao": self._gz_data_local(movimento, empresa=empresa),
                "situacao": situacao,
                "situacao_rotulo": SITUACOES_PARADO.get(situacao, ""),
                "estagio": self._gz_estagio_da_linha(
                    estagio, desde, agora, DETALHE_DO_ESTAGIO.get(situacao, ""), empresa),
                "reenviar": pedido._gz_parado_reenvio_estado(
                    agora, optout=saiu, numero=numeros[pedido.id], mensagens=mensagens),
                "sem_reenvio": False,
                "whatsapp": {"pode": bool(numero), "motivo": sem_numero},
                "optout": saiu,
                "anotacoes": n_pedido + n_lead,
            }
        for lead in leads:
            numero, sem_numero = numeros_lead[lead.id]
            n_lead, nota_lead = anotacoes.get(("crm.lead", lead.id), (0, None))
            contato = nome_seguro(lead.contact_name or lead.partner_id.name)
            nome_lead = nome_seguro(lead.name)
            empresa = lead.company_id
            movimento = max(d for d in (lead.date_last_stage_update, nota_lead, lead.create_date)
                            if d)
            linhas[(1, lead.id)] = {
                "id": lead.id,
                "ref": "l%s" % lead.id,
                "lead": True,
                "lead_nome": nome_lead,
                "entrada": self._gz_data_local(lead.create_date, empresa=empresa),
                "unidade": rotulo(empresa),
                "titular": contato or nome_lead or self.env._("(sem nome no CRM)"),
                "primeiro_nome": primeiro_nome_seguro(contato),
                "pedido": "",
                "tipo": self.env._("Lead do CRM"),
                "dependentes": [],
                "mais": 0,
                "movimentacao": self._gz_data_local(movimento, empresa=empresa),
                "situacao": "lead",
                "situacao_rotulo": lead.stage_id.name or "",
                "estagio": self._gz_estagio_da_linha(
                    lead.stage_id, lead.date_last_stage_update or lead.create_date, agora, "",
                    empresa),
                "reenviar": {"pode": False, "motivo": ""},
                "sem_reenvio": True,
                "whatsapp": {"pode": bool(numero), "motivo": sem_numero},
                "optout": bool(numero) and numero in optout,
                "anotacoes": n_lead,
            }
        return linhas

    def _gz_estagio_da_linha(self, estagio, desde, agora, detalhe, empresa=None):
        """O selo da "Situação": {"id", "nome", "cor", "dias", "detalhe"}, ou None sem estágio
        (a página mostra o selo antigo). Os dias contam pela DATA local da unidade (FD2, D1-B1):
        quem mudou ontem às 23h está "desde ontem", não "desde hoje"."""
        if not estagio:
            return None
        dias = None
        if desde:
            fuso = empresa._gz_fuso() if empresa else self._gz_fuso_link()
            local = lambda momento: pytz.utc.localize(momento).astimezone(fuso).date()  # noqa: E731
            dias = (local(agora) - local(desde)).days
        if dias is None:
            texto = ""
        elif dias <= 0:
            texto = self.env._("neste estágio desde hoje")
        elif dias == 1:
            texto = self.env._("neste estágio desde ontem")
        else:
            texto = self.env._("há %s dias neste estágio", dias)
        return {"id": estagio.id, "nome": estagio.name or "", "cor": estagio.color or 0,
                "dias": texto, "detalhe": detalhe}

    def _gz_parados_reenviar(self, registro_id):
        self.ensure_one()
        pedido = self._gz_parado(registro_id)
        if not pedido:
            return None
        # A linha do pedido travada até o fim da transação, e `parado_reenvio_em` gravado nela:
        # o segundo clique simultâneo espera, e o Odoo o repete já vendo a trava.
        self.env.cr.execute("SELECT id FROM gz_clinica_adesao WHERE id = %s FOR UPDATE",
                            (pedido.id,))
        pedido.invalidate_recordset()
        if not pedido._gz_parado_situacao():
            return {"ok": False, "registro": pedido, "empresa": pedido._gz_parado_unidade(),
                    "mensagem": self.env._(
                        "O pedido %s andou enquanto a página estava aberta: atualize a lista.",
                        pedido.name)}
        agora = fields.Datetime.now()
        numero = pedido._gz_parado_numero()
        estado = pedido._gz_parado_reenvio_estado(
            agora, optout=bool(numero[0]) and numero[0] in self._gz_numeros_optout([numero[0]]),
            numero=numero)
        if not estado["pode"]:
            return {"ok": False, "registro": pedido, "empresa": pedido._gz_parado_unidade(),
                    "mensagem": estado["motivo"]}
        momento = pedido._gz_parado_momento()
        # Um fato por reenvio: a chave leva o nº do reenvio pela página (contado com a linha do
        # pedido travada) — com o carimbo de hora, dois reenvios no mesmo segundo seriam um fato
        # só e o segundo não mandaria nada.
        feitos = self.env["gz.clinica.adesao.envio"].sudo().search_count(
            [("adesao_id", "=", pedido.id), ("chave", "=like", "%:pagina:%")])
        # FW1: o "Reenviar" da página dos termos é clique de alguém da equipe — envio manual.
        envio = pedido._gz_avisar(momento, chave="%s:pagina:%s" % (momento, feitos + 1),
                                  manual=True)
        pedido.parado_reenvio_em = agora
        pedido.message_post(
            body=self.env._("Link reenviado pela página de termos (link de %(quem)s): mensagem "
                            "\"%(m)s\" na fila.", quem=self.name, m=MOMENTOS[momento]["rotulo"]),
            message_type="notification", subtype_xmlid="mail.mt_note",
            author_id=self.env.ref("base.partner_root").id)
        partes = (pedido.t_nome or pedido.titular_id.name or "").split()
        quem = self.env._("%(n)s (%(p)s)", n=partes[0].capitalize() if partes else pedido.name,
                          p=pedido.name)
        if envio.proxima_em and envio.proxima_em > agora:
            mensagem = self.env._(
                "Link reenviado a %(quem)s: sai pelo WhatsApp a partir de %(q)s, no horário das "
                "mensagens automáticas da unidade.", quem=quem,
                q=pedido._gz_hora_local(envio.proxima_em, "%d/%m às %H:%M"))
        else:
            mensagem = self.env._("Link reenviado a %s: sai pelo WhatsApp em instantes.", quem)
        return {"ok": True, "registro": pedido, "empresa": pedido._gz_parado_unidade(),
                "mensagem": mensagem}

    def _gz_parados_whatsapp(self, registro_id):
        self.ensure_one()
        pedido = self._gz_parado(registro_id)
        numero = self._gz_numero_whatsapp(pedido) if pedido else False
        if not numero:
            return None
        # A mensagem é da unidade DO PEDIDO (no link de várias, não a "primeira" do link).
        empresa = pedido._gz_parado_unidade()
        texto = empresa._gz_adesao_whatsapp_parados(pedido)
        return {"url": "https://wa.me/%s?text=%s" % (numero, quote(texto, safe="")),
                "registro": pedido, "empresa": empresa}
