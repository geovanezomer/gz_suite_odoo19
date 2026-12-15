# -*- coding: utf-8 -*-
"""Wizard dedicado à troca de cartão — mantém a captura de dados
sensíveis isolada da assinatura em si (nunca grava número/CCV em
nenhum campo do payment.asaas.subscription)."""
from odoo import fields, models


class PaymentAsaasSubscriptionCardWizard(models.TransientModel):
    _name = "payment.asaas.subscription.card.wizard"
    _description = "Wizard - Trocar Cartão da Assinatura"

    subscription_id = fields.Many2one("payment.asaas.subscription", required=True)
    holder_name = fields.Char(string="Nome no cartão", required=True)
    card_number = fields.Char(string="Número do cartão", required=True)
    expiry_month = fields.Char(string="Mês de validade (MM)", required=True)
    expiry_year = fields.Char(string="Ano de validade (AAAA)", required=True)
    ccv = fields.Char(string="CVV", required=True)
    holder_email = fields.Char(string="E-mail do titular", required=True)
    holder_cpf_cnpj = fields.Char(string="CPF/CNPJ do titular", required=True)
    holder_postal_code = fields.Char(string="CEP do titular", required=True)
    holder_address_number = fields.Char(string="Número do endereço", required=True)
    holder_phone = fields.Char(string="Telefone do titular")

    def action_update_card(self):
        self.ensure_one()
        credit_card_payload = {
            "creditCard": {
                "holderName": self.holder_name,
                "number": self.card_number,
                "expiryMonth": self.expiry_month,
                "expiryYear": self.expiry_year,
                "ccv": self.ccv,
            },
            "creditCardHolderInfo": {
                "name": self.holder_name,
                "email": self.holder_email,
                "cpfCnpj": self.holder_cpf_cnpj,
                "postalCode": self.holder_postal_code,
                "addressNumber": self.holder_address_number,
                "phone": self.holder_phone or "",
            },
        }
        self.subscription_id._update_credit_card(credit_card_payload)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "Asaas",
                "message": "Cartão atualizado — vale a partir da próxima cobrança.",
                "type": "success",
            },
        }
