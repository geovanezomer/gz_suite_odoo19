# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Ao confirmar um pedido de venda, inscreve o parceiro automaticamente
# em qualquer Sequência do Whats MKT com gatilho "Quando um pedido de
# venda for confirmado".

from odoo import models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def action_confirm(self):
        result = super().action_confirm()

        # Conferência (onda a4): o `super()` grava o pedido com o acesso de
        # quem clicou — sem permissão de confirmar ESTE pedido, AccessError
        # antes do `sudo`. A inscrição nas sequências é consequência da
        # confirmação, não um acesso novo. Teste: test_rpc_privado.py.
        Sequence = self.env["wl.sequence"].sudo()
        for order in self:
            if order.partner_id:
                Sequence._auto_enroll_partner(order.partner_id, "order_confirmed")

        return result
