# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo import fields, models


class PaymentAsaasSubscriptionWizard(models.TransientModel):
    _name = "payment.asaas.subscription.wizard"
    _description = "Wizard - Criar Assinatura Asaas"

    provider_id = fields.Many2one(
        "payment.provider", string="Provedor", required=True,
        domain=[("code", "=", "asaas_novo"), ("state", "in", ["enabled", "test"])],
        default=lambda self: self.env["payment.provider"].search(
            [("code", "=", "asaas_novo")], limit=1).id,
    )
    invoice_id = fields.Many2one("account.move")
    sale_order_id = fields.Many2one("sale.order")
    partner_id = fields.Many2one("res.partner", string="Cliente", required=True)
    billing_type = fields.Selection([
        ("UNDEFINED", "Cliente escolhe"),
        ("BOLETO", "Boleto"),
        ("PIX", "PIX"),
        ("CREDIT_CARD", "Cartão de Crédito"),
    ], default="UNDEFINED", required=True, string="Forma")
    cycle = fields.Selection([
        ("WEEKLY", "Semanal"),
        ("BIWEEKLY", "Quinzenal"),
        ("MONTHLY", "Mensal"),
        ("QUARTERLY", "Trimestral"),
        ("SEMIANNUALLY", "Semestral"),
        ("YEARLY", "Anual"),
    ], default="MONTHLY", required=True, string="Ciclo")
    value = fields.Float(string="Valor por ciclo", required=True)
    description = fields.Char(string="Descrição")
    next_due_date = fields.Date(
        string="Primeiro vencimento", required=True,
        # `context_today`: ver os outros wizards deste modulo.
        default=lambda self: (fields.Date.context_today(self)
                              + timedelta(days=3)),
    )
    end_date = fields.Date(string="Encerrar em")
    max_payments = fields.Integer(string="Nº máximo de cobranças")
    fine_value = fields.Float(string="Multa (%)")
    interest_value = fields.Float(string="Juros (%/mês)")

    # ── Cartão de crédito (só usado se billing_type = CREDIT_CARD) ────
    # Atenção: esses dados NUNCA são gravados no registro da assinatura
    # — são usados uma única vez pra montar a chamada de criação e
    # descartados em seguida. Exige HTTPS no seu Odoo (obrigatório pela
    # própria Asaas ao capturar cartão fora da fatura hospedada).
    card_holder_name = fields.Char(string="Nome no cartão")
    card_number = fields.Char(string="Número do cartão")
    card_expiry_month = fields.Char(string="Mês de validade (MM)")
    card_expiry_year = fields.Char(string="Ano de validade (AAAA)")
    card_ccv = fields.Char(string="CVV")
    card_holder_email = fields.Char(string="E-mail do titular")
    card_holder_cpf_cnpj = fields.Char(string="CPF/CNPJ do titular")
    card_holder_postal_code = fields.Char(string="CEP do titular")
    card_holder_address_number = fields.Char(string="Número do endereço")
    card_holder_phone = fields.Char(string="Telefone do titular")

    def _build_credit_card_payload(self):
        self.ensure_one()
        if self.billing_type != "CREDIT_CARD" or not self.card_number:
            return None
        return {
            "creditCard": {
                "holderName": self.card_holder_name,
                "number": self.card_number,
                "expiryMonth": self.card_expiry_month,
                "expiryYear": self.card_expiry_year,
                "ccv": self.card_ccv,
            },
            "creditCardHolderInfo": {
                "name": self.card_holder_name,
                "email": self.card_holder_email,
                "cpfCnpj": self.card_holder_cpf_cnpj,
                "postalCode": self.card_holder_postal_code,
                "addressNumber": self.card_holder_address_number,
                "phone": self.card_holder_phone or "",
            },
        }

    def action_create_subscription(self):
        self.ensure_one()
        credit_card_payload = self._build_credit_card_payload()
        subscription = self.env["payment.asaas.subscription"].create({
            "provider_id": self.provider_id.id,
            "partner_id": self.partner_id.id,
            "billing_type": self.billing_type,
            "cycle": self.cycle,
            "value": self.value,
            "description": self.description or (self.invoice_id.name if self.invoice_id else ""),
            "next_due_date": self.next_due_date,
            "end_date": self.end_date,
            "max_payments": self.max_payments,
            "fine_value": self.fine_value,
            "interest_value": self.interest_value,
            "invoice_id": self.invoice_id.id if self.invoice_id else False,
            "sale_order_id": self.sale_order_id.id if self.sale_order_id else False,
        })
        subscription.action_create_in_asaas(credit_card_payload=credit_card_payload)
        return {
            "type": "ir.actions.act_window",
            "res_model": "payment.asaas.subscription",
            "res_id": subscription.id,
            "view_mode": "form",
            "target": "current",
        }
