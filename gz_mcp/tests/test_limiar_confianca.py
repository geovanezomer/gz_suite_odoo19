# -*- coding: utf-8 -*-
"""Mudar o limiar tem de mudar quem posta sozinho.

Auditoria da suíte, 07/09/2026: `gz_auto_postar` é store=True e o
cálculo lê um PARÂMETRO — que não entra em @api.depends. Subir o
limiar não tirava o auto-post de ninguém, e faturas seguiam postando
sob uma regra que o operador acreditava ter apertado.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_mcp")
class TestLimiarConfianca(TransactionCase):

    def setUp(self):
        super().setUp()
        self.Param = self.env["ir.config_parameter"].sudo()
        self.Param.set_param("gz_mcp.confianca_limiar", "5")
        self.forn = self.env["res.partner"].create({
            "name": "Fornecedor Confiável",
            "gz_confirmacoes_sem_edicao": 6})

    def test_atinge_o_limiar_e_posta_sozinho(self):
        self.forn.invalidate_recordset()
        self.assertTrue(self.forn.gz_auto_postar)

    def test_subir_o_limiar_retira_o_auto_post(self):
        """O defeito: sem recompute, ele continuaria postando."""
        self.assertTrue(self.forn.gz_auto_postar)
        self.Param.set_param("gz_mcp.confianca_limiar", "10")
        self.forn.invalidate_recordset()
        self.assertFalse(
            self.forn.gz_auto_postar,
            "Limiar apertado tem de valer para quem já estava liberado "
            "— senão é dinheiro se movendo por regra que o operador "
            "acredita ter mudado")

    def test_baixar_o_limiar_libera(self):
        self.Param.set_param("gz_mcp.confianca_limiar", "20")
        self.forn.invalidate_recordset()
        self.assertFalse(self.forn.gz_auto_postar)
        self.Param.set_param("gz_mcp.confianca_limiar", "3")
        self.forn.invalidate_recordset()
        self.assertTrue(self.forn.gz_auto_postar)

    def test_trava_manual_vence_o_limiar(self):
        self.forn.gz_auto_postar_bloqueado = True
        self.Param.set_param("gz_mcp.confianca_limiar", "1")
        self.forn.invalidate_recordset()
        self.assertFalse(self.forn.gz_auto_postar,
                         "Trava manual manda sobre o histórico")

    def test_limiar_invalido_cai_no_padrao(self):
        self.Param.set_param("gz_mcp.confianca_limiar", "muitas")
        self.assertEqual(
            self.env["res.partner"]._gz_limiar_confianca(), 5,
            "Config quebrada não pode derrubar a esteira")
