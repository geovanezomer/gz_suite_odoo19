# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Disparo rápido de mensagem para grupo(s) — atalho para não precisar
# criar uma campanha completa quando é só um recado pontual. Por baixo,
# usa a mesma infraestrutura de provedor (Evolution/Meta) e agora
# suporta anexos de verdade.

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.wl_provider import WlProviderError, get_provider, modo_restrito


class WlBroadcastWizard(models.TransientModel):
    _name = "wl.broadcast.wizard"
    _description = "Enviar Mensagem Rápida para Grupo(s)"

    group_ids = fields.Many2many(
        "wl.group", string="Grupos destinatários",
        domain="[('state', 'in', ['open', 'closed'])]",
    )
    message_text = fields.Text(string="Mensagem")
    attachment_ids = fields.Many2many(
        "ir.attachment", "wl_broadcast_wizard_attachment_rel",
        "wizard_id", "attachment_id", string="Anexos",
    )

    @api.constrains("message_text", "attachment_ids")
    def _check_has_content(self):
        for rec in self:
            if not (rec.message_text or "").strip() and not rec.attachment_ids:
                raise UserError(_("Digite uma mensagem ou anexe um arquivo."))

    def action_send(self):
        self.ensure_one()
        if not self.group_ids:
            raise UserError(_("Selecione ao menos um grupo."))
        if not (self.message_text or "").strip() and not self.attachment_ids:
            raise UserError(_("Digite uma mensagem ou anexe um arquivo."))

        if modo_restrito(self.env):
            # FW1: disparo para vários grupos é envio em massa — no modo restrito não sai.
            raise UserError(_("O WhatsApp está em modo restrito (Whats MKT ▸ Configurações ▸ "
                              "Envios de WhatsApp): o disparo para grupos não é enviado."))
        text = (self.message_text or "").strip()
        provider = get_provider(self.env)
        sent, errors = 0, []

        for group in self.group_ids:
            try:
                to = group.whatsapp_group_id
                if not to:
                    raise WlProviderError(
                        _("Grupo '%s' sem ID de WhatsApp configurado.") % group.name
                    )

                if self.attachment_ids:
                    if len(self.attachment_ids) == 1:
                        provider.send_media(to, self.attachment_ids[0], caption=text)
                    else:
                        for attachment in self.attachment_ids:
                            provider.send_media(to, attachment)
                        if text:
                            provider.send_text(to, text)
                else:
                    provider.send_text(to, text)

                # Espelha no Discuss para manter o histórico visível
                channel = group._get_or_create_discuss_channel()
                channel.with_context(wl_from_whatsapp=True).message_post(
                    body=text or _("[Anexo enviado ao grupo]"),
                    message_type="comment",
                    subtype_xmlid="mail.mt_comment",
                    attachment_ids=self.attachment_ids.ids,
                )
                sent += 1
            except WlProviderError as exc:
                errors.append(f"{group.name}: {str(exc)}")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{group.name}: {str(exc)}")

        msg = _("Mensagem enviada para %s grupo(s).") % sent
        if errors:
            msg += "\n" + _("Erros:") + " " + "; ".join(errors)

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Enviado ✅") if not errors else _("Enviado com erros ⚠️"),
                "message": msg,
                "type": "success" if not errors else "warning",
            },
        }
