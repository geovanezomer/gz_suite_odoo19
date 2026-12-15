# -*- coding: utf-8 -*-
from odoo import _, api, fields, models

CAMPOS = [
    "gz_trk_ativo", "gz_trk_meta_pixel_id", "gz_trk_meta_test_code",
    "gz_trk_meta_api_versao", "gz_trk_meta_correspondencia",
    "gz_trk_meta_pageview_servidor", "gz_trk_gtm_id", "gz_trk_ga4_id",
    "gz_trk_clarity_id", "gz_trk_exigir_consentimento",
    "gz_trk_ignorar_internos", "gz_trk_depuracao", "gz_trk_contato",
    "gz_trk_agendar_seletor", "gz_trk_engajamento",
    "gz_trk_abandono_segundos", "gz_trk_inscricao_lead",
]


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    gz_trk_ativo = fields.Boolean(related="website_id.gz_trk_ativo", readonly=False)
    gz_trk_meta_pixel_id = fields.Char(related="website_id.gz_trk_meta_pixel_id", readonly=False)
    gz_trk_meta_token = fields.Char(related="website_id.gz_trk_meta_token", readonly=False,
                                    groups="base.group_system")
    gz_trk_meta_test_code = fields.Char(related="website_id.gz_trk_meta_test_code", readonly=False)
    gz_trk_meta_api_versao = fields.Char(related="website_id.gz_trk_meta_api_versao", readonly=False)
    gz_trk_meta_correspondencia = fields.Boolean(related="website_id.gz_trk_meta_correspondencia", readonly=False)
    gz_trk_meta_pageview_servidor = fields.Boolean(related="website_id.gz_trk_meta_pageview_servidor", readonly=False)
    gz_trk_gtm_id = fields.Char(related="website_id.gz_trk_gtm_id", readonly=False)
    gz_trk_ga4_id = fields.Char(related="website_id.gz_trk_ga4_id", readonly=False)
    gz_trk_ga4_api_secret = fields.Char(related="website_id.gz_trk_ga4_api_secret", readonly=False,
                                        groups="base.group_system")
    gz_trk_clarity_id = fields.Char(related="website_id.gz_trk_clarity_id", readonly=False)
    gz_trk_exigir_consentimento = fields.Boolean(related="website_id.gz_trk_exigir_consentimento", readonly=False)
    gz_trk_ignorar_internos = fields.Boolean(related="website_id.gz_trk_ignorar_internos", readonly=False)
    gz_trk_depuracao = fields.Boolean(related="website_id.gz_trk_depuracao", readonly=False)
    gz_trk_contato = fields.Boolean(related="website_id.gz_trk_contato", readonly=False)
    gz_trk_agendar_seletor = fields.Char(related="website_id.gz_trk_agendar_seletor", readonly=False)
    gz_trk_engajamento = fields.Boolean(related="website_id.gz_trk_engajamento", readonly=False)
    gz_trk_abandono_segundos = fields.Integer(related="website_id.gz_trk_abandono_segundos", readonly=False)
    gz_trk_inscricao_lead = fields.Boolean(related="website_id.gz_trk_inscricao_lead", readonly=False)
    gz_trk_avisos = fields.Text(compute="_compute_gz_trk_avisos")
    gz_trk_resumo_24h = fields.Char(compute="_compute_gz_trk_avisos")

    @api.depends("website_id", "gz_trk_ativo", "gz_trk_meta_pixel_id",
                 "gz_trk_gtm_id", "gz_trk_ga4_id", "gz_trk_meta_test_code",
                 "gz_trk_exigir_consentimento")
    def _compute_gz_trk_avisos(self):
        for rec in self:
            site = rec.website_id
            if not site:
                rec.gz_trk_avisos = rec.gz_trk_resumo_24h = False
                continue
            rec.gz_trk_avisos = "\n".join("• " + a for a in site._gz_trk_avisos()) or False
            rec.gz_trk_resumo_24h = self.env["gz.tracking.event"].sudo()._gz_resumo(site)

    def action_gz_trk_testar_meta(self):
        self.ensure_one()
        ok, texto = self.env["gz.tracking.event"]._gz_testar_meta(self.website_id)
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"type": "success" if ok else "danger", "sticky": not ok,
                           "title": _("Meta respondeu") if ok else _("Meta recusou"),
                           "message": (_("Evento de teste enviado. Confira em "
                                         "Gerenciador de Eventos → Testar eventos.\n\n")
                                       if ok else "") + texto}}

    def action_gz_trk_registro(self):
        return {"type": "ir.actions.act_window", "name": _("Eventos enviados"),
                "res_model": "gz.tracking.event", "view_mode": "list,form",
                "domain": [("website_id", "=", self.website_id.id)]}
