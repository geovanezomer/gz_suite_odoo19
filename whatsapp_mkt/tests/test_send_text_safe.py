# -*- coding: utf-8 -*-
"""O contrato do send_text_safe, sem tocar rede.

Provider desconfigurado em teste → o envio real falharia; os casos
abaixo param ANTES (opt-out, teto, modo teste sem número) ou provam a
devolução do orçamento na falha.
"""
from odoo.tests import TransactionCase, tagged

from odoo.addons.whatsapp_mkt.models.wl_provider import send_text_safe


@tagged("post_install", "-at_install", "whatsapp_mkt")
class TestSendTextSafe(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.ICP = self.env["ir.config_parameter"].sudo()
        # modo REAL por padrão nos testes deste arquivo (sem desvio),
        # e sem teto salvo indicação contrária.
        self.ICP.set_param("wl.test_mode", "False")
        self.ICP.set_param("wl.max_per_hour", "0")

    def test_opted_out_para_antes_de_tudo(self):
        fone = "+5548999990001"
        self.env["wl.consent"].set_state(fone, "opted_out", "teste")
        res = send_text_safe(self.env, fone, "oi", source="t")
        self.assertEqual(res["status"], "opted_out")
        # nem uma linha de orçamento gasta:
        self.assertFalse(self.env["wl.send.log"].search(
            [("source", "=", "t")]))

    def test_teste_sem_numero_pula(self):
        self.ICP.set_param("wl.test_mode", "True")
        self.ICP.set_param("wl.test_phone", "")
        res = send_text_safe(self.env, "+5548999990002", "oi",
                             source="t2")
        self.assertEqual(res["status"], "skipped_test")

    def test_teto_cheio_adia(self):
        self.ICP.set_param("wl.max_per_hour", "1")
        # consome o único slot da hora:
        self.env["wl.rate.limiter"].consume_budget(1, source="ocupa")
        res = send_text_safe(self.env, "+5548999990003", "oi",
                             source="t3")
        self.assertEqual(res["status"], "rate_limited")

    def test_falha_devolve_orcamento(self):
        """Provider sem URL configurada → falha → release_budget."""
        self.ICP.set_param("wl.max_per_hour", "10")
        self.ICP.set_param("wl.evolution_url", "")
        res = send_text_safe(self.env, "+5548999990004", "oi",
                             source="t4")
        self.assertEqual(res["status"], "failed")
        logs = self.env["wl.send.log"].search([
            ("source", "like", "t4")])
        # reserva +1 e devolução -1: soma zero
        self.assertEqual(sum(logs.mapped("count")), 0)


@tagged("post_install", "-at_install", "whatsapp_mkt")
class TestIsBlocked(TransactionCase):
    """A grafia do estado mora num lugar só — 07/09/2026.

    Antes, clínica e gz_automation comparavam com "opt_out" e o valor
    gravado é "opted_out": a checagem nunca disparava.
    """

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal

    def test_is_blocked_reconhece_o_estado_real(self):
        fone = "+5548977770001"
        Consent = self.env["wl.consent"]
        self.assertFalse(Consent.is_blocked(fone))
        Consent.set_state(fone, "opted_out", "teste")
        self.assertTrue(Consent.is_blocked(fone),
                        "opted_out tem de bloquear")

    def test_opt_in_nao_bloqueia(self):
        fone = "+5548977770002"
        Consent = self.env["wl.consent"]
        Consent.set_state(fone, "opted_in", "teste")
        self.assertFalse(Consent.is_blocked(fone))

    def test_modo_teste_e_do_whatsapp_mkt(self):
        from odoo.addons.whatsapp_mkt.models.wl_provider import (
            is_test_mode)
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("wl.test_mode", "True")
        self.assertTrue(is_test_mode(self.env))
        ICP.set_param("wl.test_mode", False)
        ICP.set_param("gz_clinica_wa.test_mode", "True")
        self.assertFalse(is_test_mode(self.env),
                         "O parâmetro antigo da clínica não é mais lido")


    def test_numero_formatado_chega_so_com_digitos(self):
        from unittest.mock import MagicMock, patch
        provedor = MagicMock()
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("wl.test_mode", "False")
        with patch("odoo.addons.whatsapp_mkt.models.wl_provider.get_provider",
                   return_value=provedor):
            res = send_text_safe(self.env, "+55 (48) 99949-8890", "oi",
                                 source="t")
        self.assertEqual(res["status"], "sent")
        self.assertEqual(provedor.send_text.call_args[0][0], "5548999498890")


    def test_desmarcar_modo_teste_desliga(self):
        from odoo.addons.whatsapp_mkt.models.wl_provider import (
            is_test_mode)
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("wl.test_mode", False)
        self.assertFalse(is_test_mode(self.env))
