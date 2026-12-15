# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PaymentAsaasPaymentLink(models.Model):
    _name = "payment.asaas.payment.link"
    _description = "Link de Pagamento Asaas"
    _order = "create_date desc"

    name = fields.Char(string="Nome", required=True)
    provider_id = fields.Many2one("payment.provider", required=True,
                                  domain=[("code", "=", "asaas_novo")])
    asaas_id = fields.Char(string="ID Link", index=True, copy=False, readonly=True)
    url = fields.Char(string="URL", readonly=True)
    description = fields.Text(string="Descrição")
    billing_type = fields.Selection([
        ("UNDEFINED", "Cliente escolhe"),
        ("BOLETO", "Boleto"),
        ("PIX", "PIX"),
        ("CREDIT_CARD", "Cartão de Crédito"),
    ], default="UNDEFINED", string="Forma", required=True)
    charge_type = fields.Selection([
        ("DETACHED", "Avulsa"),
        ("RECURRENT", "Recorrente"),
        ("INSTALLMENT", "Parcelamento"),
    ], default="DETACHED", string="Tipo de Cobrança", required=True)
    value = fields.Float(string="Valor")
    due_date_limit_days = fields.Integer(string="Dias para vencimento", default=10)
    max_installment_count = fields.Integer(string="Máx. parcelas", default=12)
    notification_enabled = fields.Boolean(string="Notificações", default=True)
    end_date = fields.Date(string="Expira em")
    active = fields.Boolean(default=True)
    deleted = fields.Boolean(string="Excluído no Asaas", default=False)
    raw_response = fields.Text(string="Resposta API (debug)", readonly=True)

    def _build_payload(self):
        self.ensure_one()
        payload = {
            "name": self.name,
            "billingType": self.billing_type,
            "chargeType": self.charge_type,
            "description": self.description or "",
            "notificationEnabled": self.notification_enabled,
            "dueDateLimitDays": self.due_date_limit_days or 10,
        }
        # Sempre enviar o valor se estiver definido (maior que 0)
        if self.value and self.value > 0:
            payload["value"] = float(self.value)
        if self.charge_type == "INSTALLMENT" and self.max_installment_count:
            payload["maxInstallmentCount"] = self.max_installment_count
        if self.end_date:
            payload["endDate"] = self.end_date.isoformat()
        return payload

    def action_publish(self):
        for rec in self:
            # Validação: se um valor foi definido, garantir que seja positivo
            if rec.value and rec.value <= 0:
                raise UserError(_("O valor deve ser maior que zero."))
            
            client = rec.provider_id._get_asaas_client()
            payload = rec._build_payload()
            
            # Debug: logar o payload sendo enviado
            import logging
            _logger = logging.getLogger(__name__)
            _logger.info(f"Criando link de pagamento Asaas com payload: {payload}")
            
            data = client.create_payment_link(payload)
            rec.write({
                "asaas_id": data.get("id"),
                "url": data.get("url"),
                "raw_response": str(data),
            })

    def action_open_url(self):
        self.ensure_one()
        if not self.url:
            raise UserError(_("Link ainda não publicado."))
        return {"type": "ir.actions.act_url", "url": self.url, "target": "new"}

    def action_delete(self):
        for rec in self:
            if rec.asaas_id:
                rec.provider_id._get_asaas_client().delete_payment_link(rec.asaas_id)
            rec.deleted = True
            rec.active = False
