# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
#
# Wizard "Testar automação" — permite executar uma regra manualmente
# contra um lead existente. Essencial para validar templates de e-mail
# e mensagens de WhatsApp antes de ativar a automação em produção.

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class GzCrmAutomationTest(models.TransientModel):
    _name = "gz.crm.automation.test"
    _description = "Testar Automação CRM"

    automation_id = fields.Many2one(
        "gz.crm.automation",
        string="Regra a testar",
        required=True,
    )
    lead_id = fields.Many2one(
        "crm.lead",
        string="Lead / Oportunidade",
        required=True,
        help=(
            "Escolha qualquer lead ou oportunidade para receber o disparo "
            "de teste. Use um registro com seus próprios dados de contato."
        ),
    )
    ignore_prevent_reexecution = fields.Boolean(
        string="Ignorar controle de reenvio",
        default=True,
        help=(
            "Se ligado, executa a regra mesmo que o lead já tenha a tag "
            "de controle. Útil para testar várias vezes no mesmo lead."
        ),
    )

    # Preview dos dados renderizados — ajuda a conferir antes de disparar
    preview_email_subject = fields.Char(
        compute="_compute_preview",
        string="Assunto do e-mail (preview)",
    )
    preview_whatsapp = fields.Text(
        compute="_compute_preview",
        string="Mensagem WhatsApp (preview)",
    )

    @api.depends("automation_id", "lead_id")
    def _compute_preview(self):
        for rec in self:
            if not (rec.automation_id and rec.lead_id):
                rec.preview_email_subject = ""
                rec.preview_whatsapp = ""
                continue

            ctx = rec.automation_id._render_context(rec.lead_id)
            rec.preview_whatsapp = rec.automation_id._render_text(
                rec.automation_id.whatsapp_body, ctx
            )

            template = rec.automation_id.email_template_id
            if template:
                try:
                    rec.preview_email_subject = template._render_field(
                        "subject", [rec.lead_id.id]
                    )[rec.lead_id.id] or ""
                except Exception:
                    rec.preview_email_subject = template.subject or ""
            else:
                rec.preview_email_subject = ""

    def action_run(self):
        self.ensure_one()

        rule = self.automation_id
        lead = self.lead_id

        # Se pediu para ignorar o controle, remove a tag antes de rodar
        if self.ignore_prevent_reexecution and rule.tag_id in lead.tag_ids:
            lead.write({"tag_ids": [(3, rule.tag_id.id)]})

        rule._execute_on_lead(lead)

        # Busca o log mais recente para essa combinação
        log = self.env["gz.crm.automation.log"].search(
            [("automation_id", "=", rule.id), ("lead_id", "=", lead.id)],
            order="create_date desc",
            limit=1,
        )

        if not log:
            raise UserError(_("Falha inesperada: nenhum log foi gerado."))

        # Abre o log gerado para o usuário ver o resultado detalhado
        return {
            "type": "ir.actions.act_window",
            "name": _("Resultado do teste"),
            "res_model": "gz.crm.automation.log",
            "res_id": log.id,
            "view_mode": "form",
            "target": "current",
        }
