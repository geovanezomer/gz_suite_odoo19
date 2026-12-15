# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
#
# Override do crm.lead que dispara as automações no momento exato da
# criação do lead. Aqui é o ponto crítico: se este código falhar, o
# formulário do site falha. Por isso todo o disparo é envolvido em
# try/except — a criação do lead SEMPRE tem sucesso, mesmo que a
# automação falhe (a falha vai para o log da automação e para o log
# do Odoo).

import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class CrmLead(models.Model):
    _inherit = "crm.lead"

    gz_automation_log_count = fields.Integer(
        string="Execuções de automação",
        compute="_compute_gz_automation_log_count",
    )
    # Campo temporário usado pelo template de e-mail durante o envio.
    # Preenchido pela automação antes de chamar send_mail() e limpo logo
    # depois — permite usar {{ object.gz_automation_link }} no template
    # sem precisar de variáveis de contexto (ctx), que o Odoo 19 não
    # expõe nos templates QWeb da forma que as versões anteriores faziam.
    gz_automation_link = fields.Char(
        string="Link da automação",
        help="Preenchido automaticamente durante o disparo de uma regra de automação.",
        copy=False,
    )

    def _compute_gz_automation_log_count(self):
        # UM `_read_group` para o conjunto, não um `search_count` por
        # lead.
        #
        # Compute roda a cada leitura — em listagem de cem leads, eram
        # cem consultas para responder o que uma responde. E a lista de
        # oportunidades é das telas mais abertas do CRM.
        self.gz_automation_log_count = 0
        if not self.ids:
            return
        Log = self.env["gz.crm.automation.log"]
        contagem = {
            lead.id: quantos
            for lead, quantos in Log._read_group(
                [("lead_id", "in", self.ids)], ["lead_id"], ["__count"])
        }
        for rec in self:
            rec.gz_automation_log_count = contagem.get(rec.id, 0)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)

        # Isolação: a automação não pode quebrar a criação do lead.
        # Qualquer erro é logado mas não propagado.
        Automation = self.env["gz.crm.automation"]
        for rec in records:
            try:
                Automation._dispatch_for_lead(rec)
            except Exception:  # noqa: BLE001 — precisamos capturar tudo
                _logger.exception(
                    "gz_crm_automation: falha inesperada ao processar "
                    "lead %s. A criação do lead foi preservada.", rec.id
                )
        return records

    def action_view_gz_automation_logs(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Execuções de automação — %s") % self.name,
            "res_model": "gz.crm.automation.log",
            "view_mode": "list,form",
            "domain": [("lead_id", "=", self.id)],
        }
