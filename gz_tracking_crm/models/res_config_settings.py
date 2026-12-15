# -*- coding: utf-8 -*-
from odoo import _, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    gz_trk_crm_ativo = fields.Boolean(
        "Enviar os avanços do CRM ao Meta", config_parameter="gz_tracking.crm_ativo")
    gz_trk_crm_sem_origem = fields.Boolean(
        "Também leads que não vieram do site", config_parameter="gz_tracking.crm_sem_origem",
        help="Leads cadastrados pela equipe, importados ou de formulário de "
             "anúncio. Vão para o Pixel do site padrão, e o Meta os liga pelo "
             "e-mail, telefone ou ID do lead no Meta.")
    gz_trk_crm_site_padrao_id = fields.Many2one(
        "website", "Site padrão", config_parameter="gz_tracking.crm_site_padrao_id",
        help="O Pixel que recebe os avanços dos leads sem site de origem.")
    gz_trk_crm_nome = fields.Char(
        "Nome do CRM para o Meta", config_parameter="gz_tracking.crm_nome_crm",
        help="Vai no campo lead_event_source. Padrão: Odoo CRM.")

    def action_gz_trk_crm_regras(self):
        self.env["gz.tracking.crm.regra"].sudo()._gz_sugerir()
        return {"type": "ir.actions.act_window", "name": _("Estágios enviados ao Meta"),
                "res_model": "gz.tracking.crm.regra", "view_mode": "list",
                "context": {"active_test": False}}
