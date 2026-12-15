# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Ao confirmar (publicar) uma fatura de cliente, inscreve o parceiro
# automaticamente em qualquer Sequência do Whats MKT com gatilho
# "Quando uma fatura de cliente for confirmada".

from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _post(self, soft=True):
        posted = super()._post(soft=soft)

        customer_invoices = posted.filtered(
            lambda m: m.move_type in ("out_invoice", "out_refund")
        )
        if customer_invoices:
            Sequence = self.env["wl.sequence"].sudo()
            for move in customer_invoices:
                if move.partner_id:
                    Sequence._auto_enroll_partner(move.partner_id, "invoice_posted")

        return posted
