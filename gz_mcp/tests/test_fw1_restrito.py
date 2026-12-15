# -*- coding: utf-8 -*-
"""FW1 (22/10/2026): resposta automática do bot pelo WhatsApp não sai no modo restrito.

Contra o código anterior, o adaptador mandava a resposta à Cloud API.
"""
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_mcp.controllers.whatsapp_adapter import WhatsAppAdapter


@tagged("post_install", "-at_install", "gz_up_fw1")
class TestFw1BotWhatsapp(TransactionCase):

    def setUp(self):
        super().setUp()
        self.canal = self.env["ai.bot.channel"].new({
            "platform": "whatsapp", "api_token": "token", "whatsapp_phone_id": "123"})
        self.resposta = {"text": "Olá!", "metadata": {"wa_id": "5548999990055"}}

    def test_restrito_nao_responde(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "restrito")
        with patch("requests.post") as postar:
            self.assertFalse(WhatsAppAdapter().send_reply(self.canal, self.resposta))
        postar.assert_not_called()

    def test_normal_responde(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        with patch("requests.post") as postar:
            postar.return_value.json.return_value = {"messages": [{"id": "x"}]}
            postar.return_value.status_code = 200
            WhatsAppAdapter().send_reply(self.canal, self.resposta)
        postar.assert_called_once()
