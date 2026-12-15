# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Rastreamento de links: qualquer URL dentro do texto de uma mensagem é
# automaticamente trocada por um link curto rastreável antes do envio.
# Quando o destinatário clica, registramos e redirecionamos pro link
# original — mesmo princípio de click-tracking de qualquer plataforma
# de email marketing (Mailchimp, Brevo etc.), aplicado ao WhatsApp.

import re
import uuid

from odoo import api, fields, models

URL_PATTERN = re.compile(r'(https?://[^\s<>"]+)', re.IGNORECASE)


class WlLinkTracking(models.Model):
    _name = "wl.link.tracking"
    _description = "Link Rastreado WhatsApp"
    _order = "create_date desc"

    name = fields.Char(string="Nome", compute="_compute_name", store=True)
    token = fields.Char(
        string="Token", required=True, copy=False, index=True,
        default=lambda self: uuid.uuid4().hex[:16],
    )
    original_url = fields.Char(string="URL original", required=True)
    tracking_url = fields.Char(string="URL rastreada", compute="_compute_tracking_url")

    campaign_id = fields.Many2one("wl.campaign", string="Campanha")
    recipient_id = fields.Many2one("wl.campaign.recipient", string="Destinatário")
    template_id = fields.Many2one("wl.message.template", string="Template")
    target_phone = fields.Char(string="Telefone de destino")

    click_count = fields.Integer(string="Cliques", default=0)
    first_clicked_at = fields.Datetime(string="Primeiro clique em")
    last_clicked_at = fields.Datetime(string="Último clique em")
    last_referrer = fields.Char(string="Último referrer")
    last_user_agent = fields.Char(string="Último user agent")

    _token_unique = models.Constraint(
        "unique(token)", "Token de rastreamento duplicado.",
    )

    @api.depends("original_url")
    def _compute_name(self):
        for rec in self:
            rec.name = (rec.original_url or "")[:100] or "Link rastreado"

    @api.depends("token")
    def _compute_tracking_url(self):
        ICP = self.env["ir.config_parameter"].sudo()
        base = ICP.get_param("wl.redirect_base_url", "").rstrip("/")
        for rec in self:
            rec.tracking_url = f"{base}/wl/track/{rec.token}" if base else rec.original_url

    @api.private
    @api.model
    def wrap_message_urls(self, message_text, **vals):
        """Substitui cada URL encontrada no texto por um link curto
        rastreável. Se não houver URL base de rastreamento configurada,
        devolve o texto original sem alterar (falha segura).

        Fora do RPC (`@api.private`, onda a4): só o envio da campanha
        chama, em Python; lê a URL base em ``sudo``."""
        if not message_text:
            return message_text

        ICP = self.env["ir.config_parameter"].sudo()
        base = ICP.get_param("wl.redirect_base_url", "").rstrip("/")
        if not base:
            return message_text

        def _replace(match):
            url = match.group(1)
            tracking = self.create({
                "original_url": url,
                "campaign_id": vals.get("campaign_id"),
                "recipient_id": vals.get("recipient_id"),
                "template_id": vals.get("template_id"),
                "target_phone": vals.get("target_phone"),
            })
            return tracking.tracking_url

        return URL_PATTERN.sub(_replace, message_text)

    @api.private
    def register_click(self, referrer="", user_agent=""):
        """Conta o clique. Fora do RPC (`@api.private`, onda a4): quem
        chama é a rota pública ``/wl/track/<token>``, em ``sudo``."""
        now = fields.Datetime.now()
        for rec in self:
            vals = {
                "click_count": rec.click_count + 1,
                "last_clicked_at": now,
                "last_referrer": referrer or False,
                "last_user_agent": user_agent or False,
            }
            if not rec.first_clicked_at:
                vals["first_clicked_at"] = now
            rec.write(vals)
