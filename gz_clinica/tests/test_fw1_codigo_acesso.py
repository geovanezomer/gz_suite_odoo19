# -*- coding: utf-8 -*-
"""FW1 (22/10/2026): o código de acesso do paciente sai também no modo restrito do WhatsApp.

O Whats MKT passou a recusar, no restrito, o envio sem a marca de código ou de manual (a última
barreira no provedor). O código de acesso leva a marca `gz_wa_codigo`; sem ela, o paciente que pede
o código na tela não o receberia pelo WhatsApp.
"""
from unittest.mock import MagicMock, patch

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_up_fw1")
class TestFw1CodigoAcesso(TransactionCase):

    def test_codigo_sai_no_restrito(self):
        if "wl.rate.limiter" not in self.env:
            self.skipTest("sem o Whats MKT")
        ICP = self.env["ir.config_parameter"].sudo()
        for chave, valor in (("gz_whatsapp.modo_envio", "restrito"), ("wl.test_mode", "False"),
                             ("wl.provider_type", "evolution"),
                             ("wl.evolution_url", "http://evolution.invalid"),
                             ("wl.evolution_key", "chave"), ("wl.evolution_instance", "convsul")):
            ICP.set_param(chave, valor)
        paciente = self.env["res.partner"].create({"name": "Paciente FW1"})
        acesso = self.env["gz.clinica.paciente.acesso"].new({"paciente_id": paciente.id})
        resposta = MagicMock(status_code=201, content=b"{}")
        resposta.json.return_value = {"key": {"id": "X"}}
        with patch("requests.post", return_value=resposta) as postar:
            acesso._gz_enviar_codigo("5548999990066", "123456")
        postar.assert_called_once()
        self.assertIn("123456", postar.call_args.kwargs["json"]["text"])
