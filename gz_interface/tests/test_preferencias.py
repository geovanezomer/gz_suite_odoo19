# -*- coding: utf-8 -*-
"""Preferências de tela por usuário. Rodar: --test-tags gz_interface"""
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_interface")
class TestPreferencias(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        interno = cls.env.ref("base.group_user")
        cls.ana = cls.env["res.users"].create({
            "name": "Ana Pref", "login": "ana_pref_t",
            "group_ids": [(6, 0, [interno.id])]})
        cls.bia = cls.env["res.users"].create({
            "name": "Bia Pref", "login": "bia_pref_t",
            "group_ids": [(6, 0, [interno.id])]})

    def test_usuario_comum_grava_e_le_as_proprias(self):
        """Arrastar a alça salva — sem ser administrador."""
        propria = self.ana.with_user(self.ana)
        propria.write({"gz_chatter_extra": 120, "gz_form_extra": 40})
        dados = propria.read(["gz_chatter_extra", "gz_form_extra"])[0]
        self.assertEqual(dados["gz_chatter_extra"], 120)
        self.assertEqual(dados["gz_form_extra"], 40)

    def test_nao_grava_as_de_outra_pessoa(self):
        with self.assertRaises(AccessError):
            self.bia.with_user(self.ana).write({"gz_chatter_extra": 999})

    def test_padroes(self):
        self.assertEqual(self.ana.gz_chatter_extra, 0)
        self.assertEqual(self.ana.gz_row_padding, -1,
                         "-1 é 'não definido'; zero é valor válido")
        self.assertTrue(self.ana.gz_chatter_direita)
