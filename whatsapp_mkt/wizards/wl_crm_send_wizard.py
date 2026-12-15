# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.wl_provider import WlProviderError, get_provider


class WlCrmSendWizard(models.TransientModel):
    _name = "wl.crm.send.wizard"
    _description = "Enviar WhatsApp a partir do CRM"

    crm_lead_id = fields.Many2one("crm.lead", string="Oportunidade", required=True)
    phone = fields.Char(string="Telefone", required=True)
    template_id = fields.Many2one("wl.message.template", string="Usar template")
    message_text = fields.Text(string="Mensagem")
    attachment_ids = fields.Many2many(
        "ir.attachment", "wl_crm_send_wizard_attachment_rel",
        "wizard_id", "attachment_id", string="Anexos",
    )

    @api.onchange("template_id")
    def _onchange_template_id(self):
        if self.template_id:
            self.message_text = self.template_id.body

    def action_send(self):
        self.ensure_one()
        if not (self.message_text or "").strip() and not self.attachment_ids:
            raise UserError(_("Digite uma mensagem ou anexe um arquivo."))

        normalized_phone = self.env["wl.lead"].normalize_phone(self.phone)
        if not normalized_phone:
            raise UserError(_("Telefone inválido: %s") % self.phone)

        # FW1: o "Enviar" do assistente é um clique humano para UMA oportunidade — envio manual
        # (sai também no modo restrito). Manual continua respeitando o teto por hora do número.
        provider = get_provider(self.env, liberado=True)
        text = (self.message_text or "").strip()
        quantas = (len(self.attachment_ids) + (1 if text and len(self.attachment_ids) != 1 else 0)
                   ) or 1
        RateLimiter = self.env["wl.rate.limiter"]
        reservadas = RateLimiter.consume_budget(quantas, source="wl_crm_send_wizard") or 0
        if reservadas < quantas:
            if reservadas:
                RateLimiter.release_budget(reservadas, source="wl_crm_send_wizard")
            raise UserError(_("O limite de mensagens por hora do WhatsApp está cheio. Tente de "
                              "novo em alguns minutos."))
        try:
            if self.attachment_ids:
                if len(self.attachment_ids) == 1:
                    provider.send_media(normalized_phone, self.attachment_ids[0], caption=text)
                else:
                    for attachment in self.attachment_ids:
                        provider.send_media(normalized_phone, attachment)
                    if text:
                        provider.send_text(normalized_phone, text)
            else:
                provider.send_text(normalized_phone, text)
        except WlProviderError as exc:
            RateLimiter.release_budget(quantas, source="wl_crm_send_wizard")
            raise UserError(str(exc)) from exc

        # Registra no chatter da oportunidade — fica visível no histórico
        # dela sem precisar abrir mais nada.
        self.crm_lead_id.message_post(
            body=Markup(_("📱 WhatsApp enviado para %(phone)s:<br/>%(text)s")) % {
                "phone": self.phone,
                "text": (Markup("<br/>").join(text.split("\n"))
                         if text else _("[Anexo enviado]")),
            },
        )

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Enviado ✅"),
                "message": _("Mensagem enviada para %s.") % self.phone,
                "type": "success",
            },
        }
