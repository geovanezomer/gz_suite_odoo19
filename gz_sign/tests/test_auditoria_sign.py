# -*- coding: utf-8 -*-
"""Auditoria do gz_sign — 23/09/2026. Cada teste falha contra o código
anterior. Rodar: --test-tags gz_sign_auditoria
"""
import base64
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, tagged


def _pedido(env, n=1, **extra):
    vals = {"documento": base64.b64encode(b"%PDF-1.4 auditoria"),
            "documento_nome": "Termo — versão final.pdf",
            "assunto": "Auditoria", "exigir_codigo": False,
            "signatario_ids": [(0, 0, {"nome": "S%s" % i,
                                        "email": "s%s@teste.com" % i})
                               for i in range(n)]}
    vals.update(extra)
    return env["gz.sign.request"].create(vals)


@tagged("post_install", "-at_install", "gz_sign_auditoria")
class TestAuditoriaSign(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.gerente = cls.env["res.users"].create({
            "name": "Gerente de assinatura", "login": "gerente_sign_aud",
            "group_ids": [(6, 0, [
                cls.env.ref("base.group_user").id,
                cls.env.ref("gz_sign.group_gz_sign_manager").id])]})

    # ── CRÍTICA: assinatura levada para outra versão ─────────────────
    def test_reabrir_com_assinatura_e_recusado(self):
        pedido = _pedido(self.env, n=2)
        pedido.action_enviar()
        pedido.signatario_ids[0]._gz_registrar_assinatura(aceite="S0")
        with self.assertRaisesRegex(UserError, "já assinou esta versão"):
            pedido.action_reabrir()

    def test_reabrir_sem_assinatura_zera_os_signatarios(self):
        pedido = _pedido(self.env, n=2)
        pedido.action_enviar()
        pedido.signatario_ids[0]._gz_registrar_recusa("Errado")
        pedido.action_reabrir()
        self.assertEqual(set(pedido.signatario_ids.mapped("state")),
                         {"pendente"}, "Quem recusou volta a poder assinar")
        self.assertFalse(any(pedido.signatario_ids.mapped("token_hash")))
        self.assertTrue(pedido.log_ids.filtered(
            lambda l: l.acao == "reaberto"))

    # ── CRÍTICA: evidência forjada à mão ─────────────────────────────
    def test_usuario_nao_marca_signatario_como_assinado(self):
        pedido = _pedido(self.env)
        pedido.action_enviar()
        with self.assertRaisesRegex(UserError, "nunca à mão"):
            pedido.signatario_ids.with_user(self.gerente).write(
                {"state": "assinado"})

    def test_usuario_nao_troca_o_pdf_final_nem_conclui(self):
        pedido = _pedido(self.env)
        pedido.action_enviar()
        com_gerente = pedido.with_user(self.gerente)
        with self.assertRaisesRegex(UserError, "nunca à mão"):
            com_gerente.write({"documento_assinado": base64.b64encode(
                b"forjado"), "documento_assinado_hash": "0" * 64})
        with self.assertRaisesRegex(UserError, "nunca à mão"):
            com_gerente.write({"state": "assinado"})

    def test_usuario_nao_cria_pedido_ja_assinado(self):
        with self.assertRaisesRegex(UserError, "nunca à mão"):
            self.env["gz.sign.request"].with_user(self.gerente).create({
                "documento": base64.b64encode(b"x"), "state": "assinado"})

    def test_identidade_congelada_depois_de_assinar(self):
        pedido = _pedido(self.env, n=2)
        pedido.action_enviar()
        assinou = pedido.signatario_ids[0]
        assinou._gz_registrar_assinatura(aceite="S0")
        with self.assertRaisesRegex(UserError, "a assinatura é desta pessoa"):
            assinou.with_user(self.gerente).write({"documento": "111"})

    # ── ALTA: clique duplo ───────────────────────────────────────────
    def test_segundo_clique_nao_regrava_a_assinatura(self):
        pedido = _pedido(self.env, n=2)
        pedido.action_enviar()
        signatario = pedido.signatario_ids[0]
        self.assertTrue(signatario._gz_registrar_assinatura(aceite="S0",
                                                            ip="1.1.1.1"))
        self.assertFalse(signatario._gz_registrar_assinatura(aceite="S0",
                                                             ip="9.9.9.9"))
        self.assertEqual(signatario.ip_assinatura, "1.1.1.1")
        self.assertEqual(len(pedido.log_ids.filtered(
            lambda l: l.acao == "assinado")), 1)

    # ── MÉDIA ────────────────────────────────────────────────────────
    def test_teto_de_codigos_por_link(self):
        pedido = _pedido(self.env, exigir_codigo=True)
        pedido.action_enviar()
        pedido.signatario_ids.sudo().codigo_envios = 10
        enviado, msg = pedido.signatario_ids.gz_enviar_codigo()
        self.assertFalse(enviado)
        self.assertIn("Limite", msg)

    def test_reenvio_com_prazo_vencido_avisa(self):
        pedido = _pedido(self.env)
        pedido.action_enviar()
        pedido.validade = fields.Date.today() - timedelta(days=1)
        with self.assertRaisesRegex(UserError, "venceu"):
            pedido.action_reenviar()

    def test_pedido_enviado_nao_se_apaga(self):
        pedido = _pedido(self.env)
        pedido.action_enviar()
        with self.assertRaisesRegex(UserError, "cancele"):
            pedido.unlink()

    def test_regra_por_empresa_no_signatario(self):
        outra = self.env["res.company"].create({"name": "Filial B (aud)"})
        usuario_b = self.env["res.users"].create({
            "name": "Usuário B", "login": "usuario_b_sign_aud",
            "company_id": outra.id, "company_ids": [(6, 0, [outra.id])],
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_sign.group_gz_sign_user").id])]})
        pedido = _pedido(self.env)
        visiveis = self.env["gz.sign.signer"].with_user(usuario_b).search(
            [("id", "in", pedido.signatario_ids.ids)])
        self.assertFalse(visiveis, "Signatário de outra filial não aparece")


@tagged("post_install", "-at_install", "gz_sign_auditoria")
class TestDownloadNome(HttpCase):

    def test_nome_com_travessao_nao_quebra_o_download(self):
        pedido = _pedido(self.env)
        pedido.action_enviar()
        token = pedido.signatario_ids._gz_gerar_token()
        resposta = self.url_open("/gz/sign/%s/documento" % token, headers={
            # FN2: o agente padrão do `requests` é robô de prévia (página neutra, sem PDF)
            "User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/129.0 Mobile"})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("filename", resposta.headers.get(
            "Content-Disposition", ""))
