# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_opcoes")
class TestOpcoesEventos(TransactionCase):

    def test_desmarcar_desliga_e_a_tela_mostra_desligado(self):
        self.env["res.config.settings"].create(
            {"gz_event_modal_cta": False}).execute()
        self.assertFalse(self.env["gz.event.config"].is_enabled(
            "event_modal_cta"))
        self.assertFalse(self.env["res.config.settings"].create(
            {}).gz_event_modal_cta)

    def test_instalacao_nova_vem_ligada(self):
        self.env["ir.config_parameter"].sudo().search(
            [("key", "=", "gz_addons.event_modal_cta")]).unlink()
        self.assertTrue(self.env["gz.event.config"].is_enabled(
            "event_modal_cta"))
        self.assertTrue(self.env["res.config.settings"].create(
            {}).gz_event_modal_cta)
