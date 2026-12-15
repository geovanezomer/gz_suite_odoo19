# -*- coding: utf-8 -*-
"""FW2b (22/10/2026): a ponte do código do aceite devolve o resultado do WhatsApp (o `gz_clinica`
junta com o e-mail) em vez de recusar; a espera curta e o disjuntor valem (é `codigo=True`). Contra a
`fw2`: a ponte levantava UserError ("O código não foi enviado…") quando o WhatsApp falhava."""
from unittest.mock import MagicMock, patch

import requests

from odoo.tests import TransactionCase, tagged

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"


@tagged("post_install", "-at_install", "gz_up_fw2b")
class TestFw2bPonteAceite(TransactionCase):

    def setUp(self):
        super().setUp()
        ICP = self.env["ir.config_parameter"].sudo()
        for chave, valor in (("gz_whatsapp.modo_envio", "normal"), ("wl.test_mode", "False"),
                             ("wl.max_per_hour", "0")):
            ICP.set_param(chave, valor)
        self.provedor = MagicMock()
        trava = patch(PROVEDOR, return_value=self.provedor)
        trava.start()
        self.addCleanup(trava.stop)
        self.Vinculo = self.env["gz.clinica.paciente.convenio"]

    def test_saiu(self):
        resultado = self.Vinculo._gz_enviar_codigo_aceite("48999990077", "código 123456")
        self.assertEqual(resultado["status"], "sent")

    def test_falhou_devolve_e_o_disjuntor_abre(self):
        self.provedor.send_text.side_effect = requests.exceptions.ReadTimeout("Read timed out.")
        primeiro = self.Vinculo._gz_enviar_codigo_aceite("48999990077", "código 123456")
        self.assertEqual(primeiro["status"], "failed")
        segundo = self.Vinculo._gz_enviar_codigo_aceite("48999990088", "código 654321")
        self.assertTrue(segundo.get("indisponivel"))
        self.assertEqual(self.provedor.send_text.call_count, 1)
