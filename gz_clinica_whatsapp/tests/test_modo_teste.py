# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged

from odoo.addons.whatsapp_mkt.models.wl_provider import is_test_mode


@tagged("post_install", "-at_install", "gz_wa_modo_teste")
class TestModoTeste(TransactionCase):

    def _salvar(self, **vals):
        self.env["res.config.settings"].create(vals).execute()

    def test_salvar_configuracoes_nao_religa_o_modo_teste(self):
        self.env["ir.config_parameter"].sudo().set_param("wl.test_mode", False)
        self._salvar()
        self.assertFalse(is_test_mode(self.env))

    def test_a_opcao_da_clinica_liga_e_desliga(self):
        self._salvar(gz_wa_test_mode=True)
        self.assertTrue(is_test_mode(self.env))
        self._salvar(gz_wa_test_mode=False)
        self.assertFalse(is_test_mode(self.env))
