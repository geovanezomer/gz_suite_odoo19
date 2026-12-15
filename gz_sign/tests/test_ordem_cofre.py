# -*- coding: utf-8 -*-
"""Ordem de assinatura e Cofre — 24/09/2026. Rodar: --test-tags gz_sign_ordem
"""
import base64

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_sign_ordem")
class TestOrdemCofre(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_sign.codigo_exigir", False)

    def _pedido(self, ordem="sequencial"):
        return self.env["gz.sign.request"].create({
            "documento": base64.b64encode(b"%PDF-1.4 ordem"),
            "documento_nome": "o.pdf", "assunto": "Contrato em ordem",
            "exigir_codigo": False, "ordem_assinatura": ordem,
            "signatario_ids": [
                (0, 0, {"nome": "Contratante", "email": "c@t.com", "sequence": 10}),
                (0, 0, {"nome": "Testemunha", "email": "t@t.com", "sequence": 20}),
                (0, 0, {"nome": "Empresa", "email": "e@t.com", "sequence": 30})]})

    def test_sequencia_libera_um_grupo_por_vez(self):
        pedido = self._pedido()
        pedido.action_enviar()
        c, t, e = pedido.signatario_ids.sorted("sequence")
        self.assertTrue(c.token_hash, "Primeiro grupo recebe o link")
        self.assertFalse(t.token_hash or e.token_hash, "Os seguintes, não")
        pode, motivo = t._gz_link_valido()
        self.assertFalse(pode)
        self.assertIn("aguarda", motivo)
        c._gz_registrar_assinatura(aceite="C")
        self.assertTrue(t.token_hash, "Terminou o grupo: o seguinte recebe")
        self.assertFalse(e.token_hash)
        t._gz_registrar_assinatura(aceite="T")
        e._gz_registrar_assinatura(aceite="E")
        self.assertEqual(pedido.state, "assinado")
        self.assertTrue(pedido.data_conclusao)

    def test_recusa_em_sequencia_encerra(self):
        pedido = self._pedido()
        pedido.action_enviar()
        pedido.signatario_ids.sorted("sequence")[0]._gz_registrar_recusa("Não")
        self.assertEqual(pedido.state, "recusado")

    def test_paralela_libera_todos(self):
        pedido = self._pedido("paralela")
        pedido.action_enviar()
        self.assertTrue(all(pedido.signatario_ids.mapped("token_hash")))

    def test_download_do_cofre_fica_na_trilha(self):
        pedido = self._pedido("paralela")
        pedido.action_enviar()
        for s in pedido.signatario_ids:
            s._gz_registrar_assinatura(aceite=s.nome)
        acao = pedido.action_gz_baixar_assinado()
        self.assertIn("/web/content/gz.sign.request/", acao["url"])
        self.assertTrue(pedido.log_ids.filtered(
            lambda l: l.acao == "baixado" and "Cofre" in (l.notas or "")))

    def test_relatorio_recusa_periodo_vazio(self):
        relatorio = self.env["gz.sign.cofre.relatorio"].create({
            "data_inicio": "2001-01-01", "data_fim": "2001-01-31"})
        with self.assertRaisesRegex(UserError, "Nenhum documento"):
            relatorio.action_zip()
