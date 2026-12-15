# -*- coding: utf-8 -*-
"""Lead do site → evento Lead; e cada AVANÇO no funil → evento no Meta.

O Lead sai quando o formulário é enviado (etapa 1). As conversões do CRM
(etapa 2) saem quando o lead chega num estágio com regra — o Meta liga o
avanço ao anúncio de origem pelo e-mail, telefone e clique guardados no
lead desde o formulário, ou pelo lead_id dos formulários de anúncio.
"""
import logging
import time

from odoo import api, fields, models
from odoo.http import request

from odoo.addons.gz_tracking.models import normalizacao as norm
from odoo.addons.gz_tracking.models.gz_tracking import site_da_requisicao

_logger = logging.getLogger(__name__)
PARAM = "gz_tracking.crm_%s"


class CrmLead(models.Model):
    _name = "crm.lead"
    _inherit = ["crm.lead", "gz.tracking.atribuicao.mixin"]

    gz_trk_website_id = fields.Many2one(
        "website", "Site de origem", copy=False, readonly=True,
        help="O site em que o lead nasceu — é o Pixel dele que recebe os "
             "avanços do funil.")
    gz_trk_consentimento = fields.Boolean(
        "Aceitou cookies", copy=False, readonly=True,
        help="Se, ao enviar o formulário, o visitante tinha aceitado os "
             "cookies de marketing.")
    gz_trk_meta_lead_id = fields.Char(
        "ID do lead no Meta", copy=False,
        help="Para leads vindos de FORMULÁRIO DE ANÚNCIO do Meta: com ele, o "
             "Meta usa a otimização 'Conversion Leads'. Preenchido pela "
             "integração dos formulários, ou à mão.")

    @api.model_create_multi
    def create(self, vals_list):
        site = site_da_requisicao()
        do_formulario = bool(site) and request.httprequest.path.startswith("/website/form")
        if do_formulario:
            aceitou = self.env["gz.tracking"]._gz_contexto().get("consentimento", False)
            for vals in vals_list:
                vals.setdefault("gz_trk_website_id", site.id)
                vals.setdefault("gz_trk_consentimento", aceitou)
        leads = super().create(vals_list)
        if do_formulario:
            leads._gz_trk_lead()
        return leads

    def write(self, vals):
        antes = None
        if "stage_id" in vals and self._gz_trk_crm_config()["ativo"]:
            antes = {lead.id: lead.stage_id.id for lead in self}
        res = super().write(vals)
        if antes is not None:
            self.filtered(lambda l: l.stage_id.id != antes.get(l.id))._gz_trk_avanco()
        return res

    # ── Dados comuns ──────────────────────────────────────────────────
    def _gz_trk_dados_lead(self):
        self.ensure_one()
        nome, sobrenome = norm.nome_partes(self.contact_name or self.partner_name
                                           or self.partner_id.name)
        dados = {"email": self.email_from, "telefone": self.phone,
                 "nome": nome, "sobrenome": sobrenome, "cidade": self.city,
                 "uf": self.state_id.code, "cep": self.zip,
                 "pais": self.country_id.code,
                 "external_id": "p%s" % self.partner_id.id if self.partner_id else None}
        if (self.gz_trk_meta_lead_id or "").strip().isdigit():
            dados["lead_id"] = int(self.gz_trk_meta_lead_id.strip())
        return dados

    # ── Etapa 1: o lead do formulário ─────────────────────────────────
    def _gz_trk_lead(self):
        Trk = self.env["gz.tracking"].sudo()
        site = site_da_requisicao()
        for lead in self:
            valor = round(lead.expected_revenue or 0.0, 2)
            moeda = (lead.company_currency or site.currency_id).name
            Trk._gz_emitir(
                "Lead", website=site,
                custom={"content_name": lead.name, "content_category": "Formulário",
                        "lead_id": str(lead.id), "value": valor or None,
                        "currency": moeda if valor else None},
                ga4={"value": valor, "currency": moeda, "lead_source": "formulario"},
                dados=lead._gz_trk_dados_lead(), chave="lead%s" % lead.id,
                origem="crm.lead,%s" % lead.id)

    # ── Etapa 2: cada avanço no funil ─────────────────────────────────
    @api.model
    def _gz_trk_crm_config(self):
        ICP = self.env["ir.config_parameter"].sudo()
        site_id = ICP.get_param(PARAM % "site_padrao_id")
        return {
            "ativo": ICP.get_param(PARAM % "ativo") == "True",
            "sem_origem": ICP.get_param(PARAM % "sem_origem") == "True",
            "site_padrao": self.env["website"].sudo().browse(
                int(site_id) if site_id and site_id.isdigit() else 0).exists(),
            "nome_crm": ICP.get_param(PARAM % "nome_crm") or "Odoo CRM",
        }

    def _gz_trk_avanco(self):
        """Lead chegou num estágio com regra → evento no Meta.

        Uma vez por lead e estágio (id fixo "QualifiedLead.lead42"): ir e
        voltar no quadro não reenvia. Nunca interrompe quem moveu o lead."""
        config = self._gz_trk_crm_config()
        if not config["ativo"]:
            return
        regras = {r.stage_id.id: r for r in self.env["gz.tracking.crm.regra"].sudo().search(
            [("stage_id", "in", self.mapped("stage_id").ids)])}
        for lead in self.sudo():
            regra = regras.get(lead.stage_id.id)
            if not regra:
                continue
            try:
                with self.env.cr.savepoint():
                    lead._gz_trk_avanco_um(regra, config)
            except Exception:  # noqa: BLE001 — mover o lead nunca depende disto
                _logger.exception("gz_tracking: avanço do lead %s não enviado", lead.id)

    def _gz_trk_avanco_um(self, regra, config):
        self.ensure_one()
        site = self.gz_trk_website_id
        if site:
            # Veio do site: respeita o consentimento dado no formulário.
            if site.gz_trk_exigir_consentimento and site.cookies_bar \
                    and not self.gz_trk_consentimento:
                return
        elif config["sem_origem"]:
            site = config["site_padrao"]
        if not site:
            return
        dados = self._gz_trk_dados_lead()
        if not (dados.get("email") or dados.get("telefone") or dados.get("lead_id")
                or self.gz_trk_fbc):
            return   # o Meta exige ao menos um identificador do cliente
        moeda = (self.company_currency or site.currency_id).name
        custom = {"event_source": "crm", "lead_event_source": config["nome_crm"]}
        if regra.enviar_valor and self.expected_revenue:
            custom.update(value=round(self.expected_revenue, 2), currency=moeda)
        self.env["gz.tracking"]._gz_emitir(
            regra.evento, website=site, custom=custom, dados=dados,
            chave="lead%s" % self.id, navegador=False, acao="system_generated",
            quando=int(time.time()),
            contexto={"fbc": self.gz_trk_fbc, "fbp": self.gz_trk_fbp,
                      "consentimento": True},
            origem="crm.lead,%s" % self.id)
