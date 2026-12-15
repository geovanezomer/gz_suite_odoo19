# -*- coding: utf-8 -*-
"""ENG-03 (pacote 0811n, grupo B): teto por hora cheio ADIA a mensagem da régua, não a perde.

O registro do envio nasce antes de mandar (a trava de "não repetir"), e `rate_limited` virava
"falhou" — que `_ja_enviou` conta: a docstring dizia "o próximo ciclo tenta de novo", e o próximo
ciclo pulava. Na hora em que uma campanha gastasse o teto, a cobrança de nota PJ e o lembrete do
espelho de ponto se perdiam sem aviso. Vermelho contra `7bd4b8a`.
"""
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from .test_gz_regua import fonte_de_teste

ENVIO = "odoo.addons.whatsapp_mkt.models.wl_provider.send_text_safe"


@tagged("post_install", "-at_install", "gz_regua", "gz_lote_b")
class TestTetoCheioAdia(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        with fonte_de_teste(self.env):
            self.regua = self.env["gz.regua"].create({
                "name": "ENG-03", "fonte": "teste.evento", "canal": "whatsapp",
                "corpo": "Olá {nome}"})
        self.parceiro = self.env["res.partner"].create({"name": "Prestador ENG-03"})
        self.fonte = {"quando": lambda rec: fields.Datetime.now(),
                      "parceiro": lambda rec: self.parceiro,
                      "telefone": lambda rec: "5548999990081"}

    def test_teto_cheio_adia_e_o_proximo_ciclo_envia(self):
        with patch(ENVIO, return_value={"status": "rate_limited"}):
            self.assertFalse(self.regua._enviar(self.parceiro, self.fonte))
        self.assertFalse(self.regua._ja_enviou(self.parceiro),
                         "a mensagem adiada não pode contar como já enviada")
        with patch(ENVIO, return_value={"status": "sent"}):
            self.assertTrue(self.regua._enviar(self.parceiro, self.fonte))
        envios = self.env["gz.regua.envio"].search([("regua_id", "=", self.regua.id)])
        self.assertEqual(envios.mapped("state"), ["enviado"])

    def test_falha_de_verdade_continua_sem_repetir(self):
        with patch(ENVIO, return_value={"status": "failed", "error": "provedor caiu"}):
            self.assertFalse(self.regua._enviar(self.parceiro, self.fonte))
        self.assertTrue(self.regua._ja_enviou(self.parceiro))
