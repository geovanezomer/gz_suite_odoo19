# -*- coding: utf-8 -*-
"""2611 (dono, 03/11/2026): o lead do SITE que virou contrato — e com quantos dependentes.

O formulário do site ("Contado do Site - INCLUIR DEPENDENTE") e o pedido do autoatendimento nunca se
ligavam: o pedido cria o PRÓPRIO lead ("Autoatendimento · …", `lead_id`) e o do site ficava parado.
Aqui:

* **Ligação** (`gz.clinica.adesao.gz_lead_site_id`): o lead do site mais recente, de 30 dias antes
  do pedido até 1 dia depois, com o mesmo telefone (os 8 últimos dígitos: "48999519910",
  "(48) 99995-0419", "+55 48 99951-9910" e "998266433" conferem) ou o mesmo e-mail. Sem isso, no
  pedido concluído: o lead do site cujo nome é o de UM dependente aprovado (quem preencheu o site foi
  o dependente; o titular assinou com outro celular). Mais de um candidato pelo nome: não liga, só
  lista (`_gz_crm_site_carga`). Os leads ARQUIVADOS contam: a limpeza de 29/10 arquivou como
  "Duplicado" os leads do site de quem já tinha contrato — são justamente os que converteram.
  Nada é fundido nem apagado.
* **Resultado no lead** (campos armazenados, calculados em `sudo` só no cálculo — quem lê o CRM sem
  ler o autoatendimento da unidade vê os números, nunca o pedido): `gz_contrato_concluido`,
  `gz_dependentes_aprovados` (os dependentes que o pedido INCLUIU — o que "já estava na família",
  ex. pedido 217, não conta), `gz_com_dependente`, `gz_titulares_com_dep` (1 por família: o
  titular com dois pedidos, ex. 249 e 290, conta uma vez) e `gz_unidade_id` (a unidade do pedido:
  o lead do site nasce sempre na empresa do site).
* **Um registro por família na contagem do site**: o lead do site reflete o resultado e o filtro
  "Veio do site" usa SÓ ele (`gz_origem_site`); o lead do autoatendimento fica com o mesmo
  resultado para a contagem do autoatendimento — os dois filtros nunca se somam.
* **Estágio**: com o parâmetro `gz_clinica_adesao.crm_site_ganho` = True, o pedido concluído leva o
  lead do site ATIVO ao estágio de ganho. Desligado por padrão: o avanço de estágio dispara a
  conversão do Meta (gz_tracking_crm) e a decisão é do dono.
"""
import logging
import re
import unicodedata
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import SQL

_logger = logging.getLogger(__name__)

#: quantos dias ANTES do pedido o formulário do site ainda é "o mesmo contato"
JANELA_SITE_DIAS = 30
#: o formulário preenchido logo DEPOIS de abrir o pedido (no mesmo atendimento) também liga
FOLGA_SITE_DIAS = 1
#: liga/desliga o "lead do site vai a Ganho" (decisão do dono, por causa das conversões do Meta)
PARAM_SITE_GANHO = "gz_clinica_adesao.crm_site_ganho"


def fone8(texto):
    """Os 8 últimos dígitos do telefone ("" se tiver menos de 8)."""
    digitos = re.sub(r"\D", "", texto or "")
    return digitos[-8:] if len(digitos) >= 8 else ""


def nome_normalizado(nome):
    """Nome sem acento, em maiúsculas, com um espaço entre as palavras."""
    texto = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode()
    return " ".join(texto.upper().split())


class GzClinicaAdesaoSite(models.Model):
    _inherit = "gz.clinica.adesao"

    gz_lead_site_id = fields.Many2one(
        "crm.lead", "Lead do site", readonly=True, copy=False, index="btree_not_null",
        help="O contato do formulário do site que virou este pedido (pelo telefone, pelo e-mail ou "
             "pelo nome de um dependente).")
    gz_lead_site_como = fields.Selection(
        [("telefone", "Telefone"), ("email", "E-mail"), ("dependente", "Nome do dependente")],
        "Ligado ao lead do site por", readonly=True, copy=False)

    # ── o que o pedido acrescentou à família ───────────────────────────
    def _gz_dependentes_novos(self):
        """As linhas que o pedido INCLUIU na família: aprovadas e com o vínculo criado por ELE
        (`vinculo_ids`). A linha "já estava na família" (`_gz_resolver_ja_na_familia`) aponta para
        um vínculo antigo e não conta."""
        return self.sudo().dependente_ids.filtered(
            lambda linha: linha.situacao == "incluido" and linha.vinculo_id
            and linha.vinculo_id in linha.adesao_id.vinculo_ids)

    # ── achar o lead do site ───────────────────────────────────────────
    @api.model
    def _gz_sql_lead_site(self):
        """O lead do site, em SQL: um formulário (meio ou origem preenchidos) que não é o lead
        de pedido nenhum. Arquivado ou perdido também (ver o cabeçalho)."""
        return SQL("""(l.medium_id IS NOT NULL OR l.source_id IS NOT NULL)
                      AND NOT EXISTS (SELECT 1 FROM gz_clinica_adesao a WHERE a.lead_id = l.id)""")

    def _gz_site_por_contato(self):
        """(lead, "telefone"|"email") do formulário do site deste pedido, ou (vazio, False)."""
        self.ensure_one()
        reg = self.sudo()
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        fones = sorted({f for f in (fone8(reg.celular), fone8(reg.titular_id.phone)) if f})
        email = (reg.t_email or reg.titular_id.email or "").strip().lower()
        if not (fones or email) or not reg.create_date:
            return Lead, False
        inicio = reg.create_date - timedelta(days=JANELA_SITE_DIAS)
        fim = reg.create_date + timedelta(days=FOLGA_SITE_DIAS)
        self.env["crm.lead"].flush_model(["phone", "email_from", "medium_id", "source_id"])
        self.flush_model(["lead_id"])
        self.env.cr.execute(SQL("""
            SELECT l.id, right(regexp_replace(coalesce(l.phone, ''), '\\D', '', 'g'), 8) = ANY(%s)
              FROM crm_lead l
             WHERE l.create_date BETWEEN %s AND %s AND %s
               AND (right(regexp_replace(coalesce(l.phone, ''), '\\D', '', 'g'), 8) = ANY(%s)
                    OR (%s != '' AND lower(trim(coalesce(l.email_from, ''))) = %s))
             ORDER BY l.create_date DESC, l.id DESC LIMIT 1""",
            fones or [""], inicio, fim, self._gz_sql_lead_site(), fones or [""], email, email))
        achado = self.env.cr.fetchone()
        if not achado:
            return Lead, False
        return Lead.browse(achado[0]), "telefone" if achado[1] else "email"

    def _gz_site_por_dependente(self):
        """Os leads do site, ainda sem pedido, cujo nome é o de um dependente incluído (quem
        preencheu o site foi o dependente). Mais de um: ambíguo — quem chama não liga."""
        self.ensure_one()
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        nomes = {nome_normalizado(n) for n in self._gz_dependentes_novos().mapped("nome")} - {""}
        if not nomes:
            return Lead
        self.flush_model(["lead_id", "gz_lead_site_id"])
        self.env.cr.execute(SQL("""
            SELECT l.id, l.contact_name FROM crm_lead l
             WHERE %s AND l.contact_name IS NOT NULL
               AND NOT EXISTS (SELECT 1 FROM gz_clinica_adesao b WHERE b.gz_lead_site_id = l.id)""",
            self._gz_sql_lead_site()))
        return Lead.browse([lid for lid, nome in self.env.cr.fetchall()
                            if nome_normalizado(nome) in nomes])

    def _gz_ligar_lead_site(self):
        """Liga cada pedido sem lead do site. Devolve {"telefone": pedidos, "email": …,
        "dependente": …, "ambiguos": [(pedido, leads)]}. Só liga — nunca funde nem apaga."""
        Adesao = self.browse()
        feito = {"telefone": Adesao, "email": Adesao, "dependente": Adesao, "ambiguos": []}
        for rec in self.sudo().filtered(lambda r: not r.gz_lead_site_id):
            lead, como = rec._gz_site_por_contato()
            if not lead and rec.estado == "concluida":
                candidatos = rec._gz_site_por_dependente()
                if len(candidatos) > 1:
                    feito["ambiguos"].append((rec, candidatos))
                    continue
                lead, como = candidatos, "dependente" if candidatos else False
            if lead:
                rec.write({"gz_lead_site_id": lead.id, "gz_lead_site_como": como})
                feito[como] |= rec
        return feito

    # ── depois de cada sincronização do CRM ────────────────────────────
    def _gz_crm_aplicar(self):
        super()._gz_crm_aplicar()
        self._gz_crm_site_depois()

    def _gz_crm_site_depois(self):
        """Liga o lead do site e, no pedido concluído, leva o lead do site ativo a Ganho (se o
        parâmetro estiver ligado) e recalcula os leads da família inteira (o titular que já
        tinha um pedido concluído não conta duas vezes)."""
        self.ensure_one()
        rec = self.sudo()
        rec._gz_ligar_lead_site()
        if rec.estado != "concluida":
            return
        site = rec.gz_lead_site_id
        ligado = self.env["ir.config_parameter"].sudo().get_param(PARAM_SITE_GANHO) == "True"
        if ligado and site.active and not site.stage_id.is_won:
            ganho = rec._gz_crm_estagio("aprovada")
            if ganho:
                site.write({"stage_id": ganho.id})
        rec._gz_crm_familia_recalcular()

    def _gz_crm_familia_recalcular(self):
        """Os leads (do pedido e do site) de TODOS os pedidos dos titulares destes pedidos."""
        titulares = self.sudo().titular_id
        if not titulares:
            return
        pedidos = self.sudo().search([("titular_id", "in", titulares.ids)])
        leads = (pedidos.lead_id | pedidos.gz_lead_site_id).sudo().with_context(active_test=False)
        if leads:
            Lead = self.env["crm.lead"]
            for nome in Lead._GZ_CAMPOS_RESULTADO:
                self.env.add_to_compute(Lead._fields[nome], leads)
            leads.flush_recordset(list(Lead._GZ_CAMPOS_RESULTADO))

    # ── carga retroativa ───────────────────────────────────────────────
    @api.model
    def _gz_crm_site_carga(self, excluir_ids=()):
        """Liga os pedidos que já existem aos leads do site (idempotente: só os sem ligação) e
        devolve o relatório em texto: ligados por telefone, por e-mail e pelo nome do dependente,
        os ambíguos (NÃO ligados), os leads do site em Ganho sem pedido concluído, e os números
        (autoatendimento e site, por unidade). `excluir_ids`: pedidos de teste fora dos números."""
        Adesao = self.sudo()
        todos = Adesao.search([], order="id")
        feito = todos._gz_ligar_lead_site()
        todos._gz_crm_familia_recalcular()
        linhas = ["Carga retroativa: lead do site → pedido do autoatendimento", ""]
        for como, titulo in (("telefone", "Por telefone"), ("email", "Por e-mail"),
                             ("dependente", "Pelo nome do dependente")):
            linhas.append("%s: %s" % (titulo, len(feito[como])))
            linhas += ["  %s (%s) ← lead %s %s" % (p.name, p.titular_id.name or p.t_nome or "",
                                                   p.gz_lead_site_id.id,
                                                   p.gz_lead_site_id.contact_name or "")
                       for p in feito[como]]
        linhas.append("Ambíguos (não ligados): %s" % len(feito["ambiguos"]))
        linhas += ["  %s: leads %s" % (p.name, ", ".join(
            "%s %s" % (l.id, l.contact_name or "") for l in leads))
            for p, leads in feito["ambiguos"]]
        ligados = Adesao.search([("gz_lead_site_id", "!=", False)])
        ganhos = self.env["crm.lead"].sudo().with_context(active_test=False).search(
            [("gz_origem_site", "=", True), ("stage_id.is_won", "=", True)])
        estranhos = ganhos.filtered(lambda l: not ligados.filtered(
            lambda p: p.gz_lead_site_id == l and p.estado == "concluida"))
        linhas.append("Leads do site em Ganho sem pedido concluído (não corrigidos): %s"
                      % len(estranhos))
        for lead in estranhos:
            dele = ligados.filtered(lambda p, l=lead: p.gz_lead_site_id == l)
            linhas.append("  lead %s %s: %s" % (lead.id, lead.contact_name or "", ", ".join(
                "%s (%s)" % (p.name, dict(p._fields["estado"].selection).get(p.estado))
                for p in dele) or "nenhum pedido ligado"))
        linhas += [""] + self._gz_crm_site_numeros(excluir_ids)
        return "\n".join(linhas)

    @api.model
    def _gz_crm_site_numeros(self, excluir_ids=()):
        """Os números do critério de aceite, pelos MESMOS campos do CRM (os filtros da tela)."""
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        excluir = self.sudo().browse(list(excluir_ids))
        fora = excluir.lead_id | excluir.gz_lead_site_id
        saida = []
        for titulo, dominio in (
                ("Autoatendimento", [("gz_autoatendimento", "=", True)]),
                ("Vindos do site", [("gz_origem_site", "=", True)])):
            leads = Lead.search(dominio + [("gz_contrato_concluido", "=", True),
                                           ("id", "not in", fora.ids)])
            pedidos = (leads.gz_adesao_ids if titulo == "Autoatendimento"
                       else leads.gz_adesoes_site_ids).filtered(
                lambda p: p.estado == "concluida" and p not in excluir)
            saida.append("%s: %s concluídos (%s); %s titulares com dependente; %s dependentes" % (
                titulo, len(pedidos) if titulo == "Autoatendimento" else len(leads),
                "pedidos" if titulo == "Autoatendimento" else "leads, um por família",
                sum(leads.mapped("gz_titulares_com_dep")),
                sum(leads.mapped("gz_dependentes_aprovados"))))
            for unidade in leads.gz_unidade_id.sorted("id"):
                daqui = leads.filtered(lambda l, u=unidade: l.gz_unidade_id == u)
                saida.append("  %s: %s/%s" % (
                    unidade.name, sum(daqui.mapped("gz_titulares_com_dep")),
                    sum(daqui.mapped("gz_dependentes_aprovados"))))
            if titulo == "Vindos do site":
                sem = leads.filtered(lambda l: not l.gz_com_dependente)
                saida.append("  sem dependente: %s" % (", ".join(
                    sem.gz_adesoes_site_ids.titular_id.mapped("name")) or "nenhum"))
        return saida


class CrmLeadSite(models.Model):
    _inherit = "crm.lead"

    #: os campos do resultado, recalculados juntos (`_compute_gz_resultado`)
    _GZ_CAMPOS_RESULTADO = ("gz_origem_site", "gz_autoatendimento", "gz_contrato_concluido",
                            "gz_dependentes_aprovados", "gz_com_dependente",
                            "gz_titulares_com_dep", "gz_unidade_id", "gz_assinado_papel")

    gz_adesoes_site_ids = fields.One2many(
        "gz.clinica.adesao", "gz_lead_site_id", "Pedidos vindos deste lead do site", readonly=True,
        groups="base.group_system")
    gz_origem_site = fields.Boolean(
        "Veio do site", compute="_compute_gz_resultado", store=True, index=True,
        help="Lead do formulário do site (meio ou origem preenchidos), não o lead que o "
             "autoatendimento cria. Na contagem do site, é o registro da família.")
    gz_autoatendimento = fields.Boolean(
        "Lead do autoatendimento", compute="_compute_gz_resultado", store=True, index=True,
        help="O lead que o próprio pedido do autoatendimento criou.")
    gz_contrato_concluido = fields.Boolean(
        "Contrato concluído", compute="_compute_gz_resultado", store=True, index=True,
        help="Algum pedido ligado a este lead (o dele ou o que veio deste lead do site) foi "
             "concluído.")
    gz_dependentes_aprovados = fields.Integer(
        "Dependentes aprovados", compute="_compute_gz_resultado", store=True, aggregator="sum",
        help="Os dependentes que os pedidos concluídos deste lead INCLUÍRAM na família (quem já "
             "estava não conta), sem repetir a mesma pessoa.")
    gz_com_dependente = fields.Boolean(
        "Com dependente", compute="_compute_gz_resultado", store=True, index=True)
    gz_titulares_com_dep = fields.Integer(
        "Titulares com dependente", compute="_compute_gz_resultado", store=True,
        aggregator="sum",
        help="1 para a família (o titular) com dependente incluído: o titular com dois pedidos "
             "conta uma vez, no lead do primeiro pedido concluído com dependente. Some esta "
             "coluna para contar famílias.")
    gz_unidade_id = fields.Many2one(
        "res.company", "Unidade do pedido", compute="_compute_gz_resultado", store=True,
        index=True,
        help="A unidade do pedido ligado (o lead do site nasce sempre na empresa do site).")
    #: 20/11 (dono): o "Fechamentos Comercial" sem os contratos assinados à mão no balcão.
    gz_assinado_papel = fields.Boolean(
        "Assinado em papel", compute="_compute_gz_resultado", store=True, index=True,
        help="Algum termo dos pedidos concluídos deste lead foi assinado em papel (à mão, no "
             "balcão).")
    gz_pedidos_count = fields.Integer("Pedidos do autoatendimento",
                                      compute="_compute_gz_pedidos_count")

    def _gz_pedidos(self):
        """Os pedidos deste lead: o dele (autoatendimento) e os que vieram dele (site)."""
        self.ensure_one()
        lead = self.sudo().with_context(active_test=False)
        return lead.gz_adesao_ids | lead.gz_adesoes_site_ids

    @api.depends("medium_id", "source_id", "gz_adesao_ids", "gz_adesao_ids.estado",
                 "gz_adesao_ids.vinculo_ids", "gz_adesao_ids.dependente_ids.situacao",
                 "gz_adesao_ids.dependente_ids.vinculo_id", "gz_adesao_ids.company_id",
                 "gz_adesoes_site_ids", "gz_adesoes_site_ids.estado",
                 "gz_adesoes_site_ids.vinculo_ids", "gz_adesoes_site_ids.dependente_ids.situacao",
                 "gz_adesoes_site_ids.dependente_ids.vinculo_id",
                 "gz_adesoes_site_ids.company_id",
                 "gz_adesao_ids.contrato_id.assinatura_meio",
                 "gz_adesao_ids.termo_ids.assinatura_meio",
                 "gz_adesoes_site_ids.contrato_id.assinatura_meio",
                 "gz_adesoes_site_ids.termo_ids.assinatura_meio")
    def _compute_gz_resultado(self):
        Adesao = self.env["gz.clinica.adesao"].sudo()
        for lead in self:
            pedidos = lead._gz_pedidos()
            proprio = bool(lead.sudo().gz_adesao_ids)
            concluidos = pedidos.filtered(lambda p: p.estado == "concluida")
            novos = concluidos._gz_dependentes_novos()
            pessoas = {linha.vinculo_id.paciente_id.id or ("l%s" % linha.id) for linha in novos}
            # o titular conta UMA vez: no lead do primeiro pedido concluído que incluiu alguém
            titulares = 0
            for titular in concluidos.titular_id:
                com_dep = Adesao.search([("titular_id", "=", titular.id),
                                         ("estado", "=", "concluida")], order="id"
                                        ).filtered(lambda p: p._gz_dependentes_novos())
                if com_dep and com_dep[0] in concluidos:
                    titulares += 1
            lead.gz_autoatendimento = proprio
            lead.gz_origem_site = not proprio and bool(lead.medium_id or lead.source_id)
            lead.gz_contrato_concluido = bool(concluidos)
            lead.gz_dependentes_aprovados = len(pessoas)
            lead.gz_com_dependente = bool(pessoas)
            lead.gz_titulares_com_dep = titulares
            lead.gz_unidade_id = (concluidos or pedidos)[:1].company_id
            lead.gz_assinado_papel = "papel" in (
                concluidos.contrato_id | concluidos.termo_ids).mapped("assinatura_meio")
        return True

    # ── a origem "Comercial" (20/11) ───────────────────────────────────
    _GZ_XMLID_COMERCIAL = "utm_origem_comercial"

    @api.model
    def _gz_origem_comercial(self):
        """A origem "Comercial" (`utm.source`) do lead do autoatendimento que nasce sem origem."""
        origem = self.env.ref("gz_clinica_adesao.%s" % self._GZ_XMLID_COMERCIAL,
                              raise_if_not_found=False)
        return origem or self._gz_origem_comercial_garantir()

    @api.model
    def _gz_origem_comercial_garantir(self):
        """Na instalação/-u (`data/crm_origem.xml`): a origem "Comercial" com o xmlid do módulo.
        Reaproveita a que já existe com esse nome (o dono criou à mão em 19/11) — não cria outra."""
        origem = self.env.ref("gz_clinica_adesao.%s" % self._GZ_XMLID_COMERCIAL,
                              raise_if_not_found=False)
        if origem:
            return origem
        Origem = self.env["utm.source"].sudo()
        origem = Origem.search([("name", "=", "Comercial")], order="id", limit=1) \
            or Origem.create({"name": "Comercial"})
        self.env["ir.model.data"].sudo().create({
            "module": "gz_clinica_adesao", "name": self._GZ_XMLID_COMERCIAL,
            "model": "utm.source", "res_id": origem.id, "noupdate": True})
        return origem

    def _compute_gz_pedidos_count(self):
        for lead in self:
            lead.gz_pedidos_count = len(lead._gz_pedidos())

    def action_gz_pedidos_autoatendimento(self):
        """O botão "Pedido do autoatendimento": a lista dos pedidos deste lead, pela ação dos
        pedidos — o acesso de quem abre (unidade, papel) vale como sempre."""
        self.ensure_one()
        acao = self.env["ir.actions.act_window"]._for_xml_id(
            "gz_clinica_adesao.action_gz_clinica_adesao")
        # sem sudo: o botão é chamável por RPC — quem não lê o autoatendimento (ACL) recebe o
        # AccessError, e a regra por unidade só deixa ver os pedidos da unidade de quem clica
        pedidos = self.env["gz.clinica.adesao"].search(
            ["|", ("lead_id", "=", self.id), ("gz_lead_site_id", "=", self.id)])
        acao.update({"domain": [("id", "in", pedidos.ids)], "context": {"create": False}})
        if len(pedidos) == 1:
            acao.update({"view_mode": "form", "views": [(False, "form")], "res_id": pedidos.id})
        return acao
