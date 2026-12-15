# -*- coding: utf-8 -*-
"""Notificações Asaas (régua de cobrança) — espelho local por cliente.

A Asaas cria automaticamente um conjunto fixo de notificações por
cliente (uma por evento: cobrança criada, recebida, vencida, aviso de
vencimento etc.). Não dá pra criar nem excluir — só sincronizar (ver o
que existe) e ajustar (canal, ligado/desligado, dias de antecedência).
"""
from odoo import _, api, fields, models


class PaymentAsaasNotification(models.Model):
    _name = "payment.asaas.notification"
    _description = "Notificação Asaas (régua de cobrança)"
    _order = "partner_id, event"
    _rec_name = "event"

    provider_id = fields.Many2one(
        "payment.provider", string="Provedor", required=True, ondelete="restrict",
        domain=[("code", "=", "asaas_novo")],
    )
    partner_id = fields.Many2one("res.partner", string="Cliente", required=True)
    asaas_id = fields.Char(string="ID Notificação", required=True, index=True, readonly=True)

    event = fields.Selection([
        ("PAYMENT_CREATED", "Cobrança criada"),
        ("PAYMENT_RECEIVED", "Cobrança recebida"),
        ("PAYMENT_OVERDUE", "Cobrança vencida"),
        ("PAYMENT_DUEDATE_WARNING", "Aviso de vencimento próximo"),
        ("PAYMENT_UPDATED", "Cobrança atualizada"),
        ("PAYMENT_ANTICIPATED", "Cobrança antecipada"),
        ("PAYMENT_CREATED_WITH_DISCOUNT", "Cobrança criada c/ desconto"),
        ("SEND_LINHA_DIGITAVEL", "Envio da linha digitável"),
    ], string="Evento", readonly=True,
        help="Tipo de notificação — fixo, definido pela própria Asaas.")

    enabled = fields.Boolean(string="Ativa")
    schedule_offset = fields.Integer(
        string="Dias de antecedência",
        help="Só usado no 'Aviso de vencimento próximo' — quantos dias "
             "antes do vencimento avisar o cliente.",
    )

    email_enabled_for_customer = fields.Boolean(string="E-mail p/ cliente")
    sms_enabled_for_customer = fields.Boolean(string="SMS p/ cliente")
    whatsapp_enabled_for_customer = fields.Boolean(string="WhatsApp p/ cliente")
    phone_call_enabled_for_customer = fields.Boolean(
        string="Robô de voz p/ cliente",
        help="Exige que o cliente tenha telefone fixo ou móvel cadastrado.",
    )
    email_enabled_for_provider = fields.Boolean(string="E-mail p/ você")
    sms_enabled_for_provider = fields.Boolean(string="SMS p/ você")

    # ------------------------------------------------------------------
    @api.model
    def _sync_for_partner(self, provider, partner):
        """Busca as notificações do cliente na Asaas e garante que
        todas tenham o espelho local — chamado ao clicar 'Sincronizar'."""
        customer_id = partner._asaas_get_or_create_customer(provider)
        client = provider._get_asaas_client()
        data = client.list_customer_notifications(customer_id)
        records = self.env["payment.asaas.notification"]
        for item in (data.get("data") or []):
            rec = self.search([("asaas_id", "=", item.get("id"))], limit=1)
            vals = {
                "provider_id": provider.id,
                "partner_id": partner.id,
                "asaas_id": item.get("id"),
                "event": item.get("event"),
                "enabled": item.get("enabled", False),
                "schedule_offset": item.get("scheduleOffset") or 0,
                "email_enabled_for_customer": item.get("emailEnabledForCustomer", False),
                "sms_enabled_for_customer": item.get("smsEnabledForCustomer", False),
                "whatsapp_enabled_for_customer": item.get("whatsappEnabledForCustomer", False),
                "phone_call_enabled_for_customer": item.get("phoneCallEnabledForCustomer", False),
                "email_enabled_for_provider": item.get("emailEnabledForProvider", False),
                "sms_enabled_for_provider": item.get("smsEnabledForProvider", False),
            }
            if rec:
                rec.write(vals)
                records |= rec
            else:
                records |= self.create(vals)
        return records

    def action_save(self):
        """Manda o ajuste desta notificação de volta pra Asaas."""
        for rec in self:
            payload = {
                "enabled": rec.enabled,
                "emailEnabledForCustomer": rec.email_enabled_for_customer,
                "smsEnabledForCustomer": rec.sms_enabled_for_customer,
                "whatsappEnabledForCustomer": rec.whatsapp_enabled_for_customer,
                "phoneCallEnabledForCustomer": rec.phone_call_enabled_for_customer,
                "emailEnabledForProvider": rec.email_enabled_for_provider,
                "smsEnabledForProvider": rec.sms_enabled_for_provider,
            }
            if rec.event == "PAYMENT_DUEDATE_WARNING":
                payload["scheduleOffset"] = rec.schedule_offset
            rec.provider_id._get_asaas_client().update_notification(rec.asaas_id, payload)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Asaas"),
                "message": _("Notificação(ões) atualizada(s)."),
                "type": "success",
            },
        }
