# -*- coding: utf-8 -*-
"""Adiciona ação 'Gerar cobrança Asaas' em faturas de cliente."""
from datetime import date, timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    asaas_charge_ids = fields.One2many("payment.asaas.charge", "invoice_id",
                                       string="Cobranças Asaas")
    asaas_charge_count = fields.Integer(compute="_compute_asaas_charge_count")
    asaas_subscription_ids = fields.One2many(
        "payment.asaas.subscription", "invoice_id", string="Assinaturas Asaas"
    )
    asaas_subscription_count = fields.Integer(compute="_compute_asaas_charge_count")

    def _compute_asaas_charge_count(self):
        for move in self:
            move.asaas_charge_count = len(move.asaas_charge_ids)
            move.asaas_subscription_count = len(move.asaas_subscription_ids)

    def action_asaas_create_subscription(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Criar Assinatura Asaas"),
            "res_model": "payment.asaas.subscription.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_invoice_id": self.id,
                "default_partner_id": self.partner_id.id,
                "default_value": self.amount_residual or self.amount_total,
                "default_description": self.name or self.ref or "",
            },
        }

    def action_open_asaas_subscriptions(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Assinaturas Asaas"),
            "res_model": "payment.asaas.subscription",
            "view_mode": "list,form",
            "domain": [("invoice_id", "=", self.id)],
        }

    def action_asaas_create_charge(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Gerar Cobrança Asaas"),
            "res_model": "payment.asaas.charge.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_invoice_id": self.id,
                "default_partner_id": self.partner_id.id,
                "default_value": self.amount_residual or self.amount_total,
                # `context_today`: `date.today()` e a data do servidor,
                # em UTC — depois das 21h em Brasilia adianta o
                # vencimento em um dia.
                "default_due_date": (
                    self.invoice_date_due
                    or (fields.Date.context_today(self)
                        + timedelta(days=3))),
                "default_description": self.name or self.ref or "",
            },
        }

    def action_open_asaas_charges(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Cobranças Asaas"),
            "res_model": "payment.asaas.charge",
            "view_mode": "list,form",
            "domain": [("invoice_id", "=", self.id)],
        }
