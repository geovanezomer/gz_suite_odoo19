# -*- coding: utf-8 -*-
"""FW1 (22/10/2026): a entrega do documento no modo restrito do WhatsApp.

Este módulo fala direto com a Evolution e lê a mesma chave global `gz_whatsapp.modo_envio`. A
entrega é automática (consequência da emissão): no restrito vai só por e-mail. Contra o código
anterior, o PDF saía pelo WhatsApp.
"""
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_up_fw1")
class TestFw1EntregaWhatsapp(TransactionCase):

    def setUp(self):
        super().setUp()
        self.ICP = self.env["ir.config_parameter"].sudo()
        self.env.company.write({"gz_emissao_whatsapp_ativo": True})
        self.registro = self.env["gz.emissao.registro"].new({"company_id": self.env.company.id})

    def test_restrito_nao_chama_a_evolution(self):
        self.ICP.set_param("gz_whatsapp.modo_envio", "restrito")
        with patch("requests.post") as postar:
            linha = self.registro._gz_canal_whatsapp("nota.pdf", b"%PDF")
        postar.assert_not_called()
        self.assertIn("modo restrito", linha)

    def test_chave_ausente_vale_restrito(self):
        self.ICP.search([("key", "=", "gz_whatsapp.modo_envio")]).unlink()
        self.assertTrue(self.registro._gz_whatsapp_restrito())
        self.ICP.set_param("gz_whatsapp.modo_envio", "normal")
        self.assertFalse(self.registro._gz_whatsapp_restrito())
