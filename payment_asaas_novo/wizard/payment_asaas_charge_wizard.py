# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError


class PaymentAsaasChargeWizard(models.TransientModel):
    _name = "payment.asaas.charge.wizard"
    _description = "Wizard - Gerar Cobrança Asaas"

    provider_id = fields.Many2one(
        "payment.provider", string="Provedor", required=True,
        domain=[("code", "=", "asaas_novo"), ("state", "in", ["enabled", "test"])],
        default=lambda self: self.env["payment.provider"].search(
            [("code", "=", "asaas_novo")], limit=1).id,
    )
    invoice_id = fields.Many2one("account.move")
    partner_id = fields.Many2one("res.partner", string="Cliente", required=True)
    billing_type = fields.Selection([
        ("UNDEFINED", "Cliente escolhe"),
        ("BOLETO", "Boleto"),
        ("PIX", "PIX"),
        ("CREDIT_CARD", "Cartão de Crédito"),
    ], default="UNDEFINED", required=True, string="Forma")
    value = fields.Float(string="Valor Total", required=True)
    due_date = fields.Date(string="Vencimento", required=True,
                           # `context_today`: default de tela precisa ser
                           # o dia de QUEM OPERA, nao o do servidor em UTC.
                           default=lambda self: (
                               fields.Date.context_today(self)
                               + timedelta(days=3)))
    description = fields.Char(string="Descrição")
    installment_count = fields.Integer(string="Nº Parcelas", default=1,
                                       help="Use > 1 para parcelar (apenas BOLETO/PIX/CREDIT_CARD/UNDEFINED).")
    fine_value = fields.Float(string="Multa (%)", default=0.0)
    interest_value = fields.Float(string="Juros (%/mês)", default=0.0)
    discount_value = fields.Float(string="Desconto (R$)")
    discount_due_days = fields.Integer(string="Desconto até (dias antes venc.)", default=0)

    def action_create_charge(self):
        self.ensure_one()
        customer_id = self.partner_id._asaas_get_or_create_customer(self.provider_id)
        payload = {
            "customer": customer_id,
            "billingType": self.billing_type,
            "dueDate": self.due_date.isoformat(),
            "description": self.description or "",
            "externalReference": self.invoice_id and self.invoice_id.name or f"odoo-{self.id}",
        }
        if self.installment_count and self.installment_count > 1:
            payload["installmentCount"] = self.installment_count
            payload["installmentValue"] = round(self.value / self.installment_count, 2)
        else:
            payload["value"] = self.value

        if self.fine_value:
            payload["fine"] = {"value": self.fine_value, "type": "PERCENTAGE"}
        if self.interest_value:
            payload["interest"] = {"value": self.interest_value, "type": "PERCENTAGE"}
        if self.discount_value:
            payload["discount"] = {
                "value": self.discount_value,
                "dueDateLimitDays": self.discount_due_days or 0,
                "type": "FIXED",
            }

        client = self.provider_id._get_asaas_client()
        data = client.create_payment(payload)
        charge = self.env["payment.asaas.charge"]._sync_from_asaas(self.provider_id, data)
        if self.invoice_id:
            charge.invoice_id = self.invoice_id.id
        # PIX QR
        if self.billing_type == "PIX":
            try:
                qr = client.get_pix_qrcode(data["id"])
                charge.write({
                    "pix_qrcode_payload": qr.get("payload"),
                    "pix_qrcode_image": qr.get("encodedImage"),
                })
            except Exception:
                pass
        return {
            "type": "ir.actions.act_window",
            "res_model": "payment.asaas.charge",
            "res_id": charge.id,
            "view_mode": "form",
            "target": "current",
        }
