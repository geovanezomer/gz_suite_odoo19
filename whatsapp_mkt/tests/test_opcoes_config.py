# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_opcoes")
class TestOpcoesWhatsapp(TransactionCase):

    def test_desmarcar_opt_in_desliga_e_a_tela_mostra_desligado(self):
        self.env["res.config.settings"].create(
            {"wl_require_opt_in": False}).execute()
        self.assertEqual(self.env["ir.config_parameter"].sudo().get_param(
            "wl.require_opt_in"), "False")
        self.assertFalse(self.env["res.config.settings"].create(
            {}).wl_require_opt_in)
