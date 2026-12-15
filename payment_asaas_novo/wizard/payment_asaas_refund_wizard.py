# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class PaymentAsaasRefundWizard(models.TransientModel):
    _name = "payment.asaas.refund.wizard"
    _description = "Wizard - Estornar Cobrança Asaas"

    charge_id = fields.Many2one("payment.asaas.charge", string="Cobrança", required=True)
    billing_type = fields.Selection(related="charge_id.billing_type", readonly=True)
    refund_type = fields.Selection([
        ("full", "Estorno Total"),
        ("partial", "Estorno Parcial"),
    ], default="full", required=True)
    value = fields.Float(string="Valor a estornar")
    description = fields.Char(string="Motivo")

    def action_refund(self):
        self.ensure_one()
        client = self.charge_id.provider_id._get_asaas_client()

        if self.charge_id.billing_type == "BOLETO":
            # Fluxo totalmente diferente — não devolve o valor na hora,
            # a Asaas manda um link pro cliente preencher dados
            # bancários e enviar documento antes de processar de fato.
            data = client.refund_bank_slip(self.charge_id.asaas_id)
            request_url = (data or {}).get("requestUrl")
            self.charge_id.write({"bank_slip_refund_request_url": request_url})
            if not request_url:
                raise UserError(_(
                    "A Asaas não retornou o link de estorno de boleto — "
                    "confira se a cobrança realmente está paga e é elegível."
                ))
            return {
                "type": "ir.actions.act_window",
                "name": _("Link de Estorno de Boleto"),
                "res_model": "payment.asaas.charge",
                "res_id": self.charge_id.id,
                "view_mode": "form",
                "target": "current",
            }

        value = self.value if self.refund_type == "partial" else None
        data = client.refund_payment(self.charge_id.asaas_id, value=value, description=self.description)
        self.env["payment.asaas.charge"]._sync_from_asaas(self.charge_id.provider_id, data)
        return {"type": "ir.actions.act_window_close"}
