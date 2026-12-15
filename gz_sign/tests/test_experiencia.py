# -*- coding: utf-8 -*-
"""Experiência e operação da assinatura. Rodar: --test-tags gz_sign_exp"""
import base64
import io
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, tagged


def _pdf(texto, paginas=1):
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for n in range(paginas):
        c.drawString(100, 750, "%s %s" % (texto, n + 1))
        c.showPage()
    c.save()
    return base64.b64encode(buf.getvalue())


def _paginas(conteudo):
    try:
        from pypdf import PdfReader
    except ImportError:
        from PyPDF2 import PdfReader
    return len(PdfReader(io.BytesIO(base64.b64decode(conteudo))).pages)


def _preparar(env):
    icp = env["ir.config_parameter"].sudo()
    icp.set_param("gz_sign.codigo_exigir", False)
    icp.set_param("gz_sign.link_email", "True")
    icp.set_param("gz_sign.percorrer_documento", False)
    icp.set_param("gz_sign.lembrete_ativo", "True")
    icp.set_param("gz_sign.lembrete_intervalo_dias", "2")
    icp.set_param("gz_sign.lembrete_max", "3")
    icp.set_param("gz_sign.avisar_cada_assinatura", "True")


def _pedido(env, signatarios, **extra):
    vals = {"documento": _pdf("Principal"), "documento_nome": "p.pdf",
            "assunto": "Experiência", "exigir_codigo": False,
            "signatario_ids": [(0, 0, s) for s in signatarios]}
    vals.update(extra)
    return env["gz.sign.request"].create(vals)


@tagged("post_install", "-at_install", "gz_sign_exp")
class TestExperiencia(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        _preparar(self.env)

    def test_documentos_adicionais_viram_um_so(self):
        pedido = _pedido(self.env, [{"nome": "A", "email": "a@t.com"}],
                         documento_extra_ids=[(0, 0, {
                             "nome": "Anexo", "arquivo": _pdf("Extra", 2)})])
        pedido.action_enviar()
        self.assertEqual(_paginas(pedido.documento), 3)
        self.assertTrue(pedido.documento_hash)

    def test_reabrir_e_reenviar_nao_duplica_paginas(self):
        pedido = _pedido(self.env, [{"nome": "A", "email": "a@t.com"}],
                         documento_extra_ids=[(0, 0, {
                             "nome": "Anexo", "arquivo": _pdf("Extra", 2)})])
        pedido.action_enviar()
        pedido.action_cancelar()
        pedido.action_reabrir()
        pedido.action_enviar()
        self.assertEqual(_paginas(pedido.documento), 3)

    def test_adicional_precisa_ser_pdf(self):
        with self.assertRaisesRegex(ValidationError, "não é um PDF"):
            _pedido(self.env, [{"nome": "A", "email": "a@t.com"}],
                    documento_extra_ids=[(0, 0, {
                        "nome": "Foto", "arquivo": base64.b64encode(b"xx")})])

    def test_so_copia_nao_assina_e_recebe_o_final(self):
        pedido = _pedido(self.env, [
            {"nome": "Assina", "email": "a@t.com"},
            {"nome": "Copia", "email": "c@t.com", "funcao": "copia"}])
        pedido.action_enviar()
        assina, copia = pedido.signatario_ids.sorted("id")
        self.assertEqual(pedido.total_signatarios, 1)
        self.assertFalse(copia.token_hash, "Cópia não recebe link")
        assina._gz_registrar_assinatura(aceite="Assina")
        self.assertEqual(pedido.state, "assinado")
        final = self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.request"), ("res_id", "=", pedido.id)])
        self.assertIn("c@t.com", final.mapped("email_to"))

    def test_reenviar_so_para_uma_pessoa(self):
        pedido = _pedido(self.env, [{"nome": "A", "email": "a@t.com"},
                                    {"nome": "B", "email": "b@t.com"}])
        pedido.action_enviar()
        a, b = pedido.signatario_ids.sorted("id")
        hash_a, hash_b = a.token_hash, b.token_hash
        b.email = "b.corrigido@t.com"
        b.action_gz_reenviar()
        self.assertEqual(a.token_hash, hash_a, "A não é afetado")
        self.assertNotEqual(b.token_hash, hash_b)
        a._gz_registrar_assinatura(aceite="A")
        with self.assertRaisesRegex(UserError, "não está aguardando"):
            a.action_gz_reenviar()

    def test_prazo_vencido_e_prorrogacao(self):
        pedido = _pedido(self.env, [{"nome": "A", "email": "a@t.com"}])
        pedido.action_enviar()
        pedido.validade = fields.Date.today() - timedelta(days=1)
        self.env["gz.sign.request"]._cron_gz_sign_diario()
        self.assertEqual(pedido.state, "vencido")
        pode, motivo = pedido.signatario_ids._gz_link_valido()
        self.assertFalse(pode)
        self.assertIn("prazo", motivo)
        self.assertTrue(pedido.message_ids.filtered(
            lambda m: pedido.responsavel_id.partner_id in m.partner_ids))
        pedido.validade = fields.Date.today() + timedelta(days=5)
        pedido.action_reenviar()
        self.assertEqual(pedido.state, "enviado")

    def test_lembrete_automatico(self):
        pedido = _pedido(self.env, [{"nome": "A", "email": "a@t.com"}])
        pedido.action_enviar()
        signatario = pedido.signatario_ids
        antigo = signatario.token_hash
        signatario.sudo().link_enviado_em = fields.Datetime.now() - \
            timedelta(days=3)
        self.env["gz.sign.request"]._cron_gz_sign_diario()
        self.assertNotEqual(signatario.token_hash, antigo)
        self.assertEqual(signatario.lembretes_enviados, 1)

    def test_aviso_ao_responsavel_a_cada_assinatura(self):
        pedido = _pedido(self.env, [{"nome": "A", "email": "a@t.com"},
                                    {"nome": "B", "email": "b@t.com"}])
        pedido.action_enviar()
        pedido.signatario_ids.sorted("id")[0]._gz_registrar_assinatura(
            aceite="A")
        avisos = pedido.message_ids.filtered(
            lambda m: pedido.responsavel_id.partner_id in m.partner_ids)
        self.assertTrue(avisos.filtered(lambda m: "1 de 2" in (m.body or "")))

    def test_cancelamento_com_motivo_avisa(self):
        pedido = _pedido(self.env, [{"nome": "A", "email": "a@t.com"}])
        pedido.action_enviar()
        self.env["gz.sign.cancelar"].create({
            "request_id": pedido.id, "motivo": "Dado errado",
            "avisar": True}).action_confirmar()
        self.assertEqual(pedido.state, "cancelado")
        pode, motivo = pedido.signatario_ids._gz_link_valido()
        self.assertIn("Dado errado", motivo)
        self.assertTrue(self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.signer"),
            ("res_id", "=", pedido.signatario_ids.id),
            ("subject", "ilike", "cancelado")]))

    def test_painel(self):
        pedido = _pedido(self.env, [{"nome": "Ana", "email": "a@t.com"},
                                    {"nome": "Bia", "email": "b@t.com"}])
        pedido.action_enviar()
        ana = pedido.signatario_ids.sorted("id")[0]
        ana.sudo().state = "visualizado"
        pedido.invalidate_recordset()
        self.assertIn("Ana", pedido.faltam_resumo)
        self.assertTrue(pedido.visto_sem_assinar)


@tagged("post_install", "-at_install", "gz_sign_exp")
class TestPortalExperiencia(HttpCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        _preparar(self.env)

    def _abrir(self, **extra):
        pedido = _pedido(self.env, [{"nome": "Ana", "email": "a@t.com"}],
                         **extra)
        pedido.action_enviar()
        return pedido, pedido.signatario_ids._gz_gerar_token()

    def test_exige_percorrer_o_documento(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_sign.percorrer_documento", "True")
        # "Li e concordo" marcado: a base pode ter a leitura obrigatória
        # ligada, que recusa antes da checagem que este teste prova.
        pedido, token = self._abrir()
        resposta = self.url_open("/gz/sign/%s/assinar" % token,
                                 data={"aceite": "Ana", "conferido": "1"})
        self.assertIn("última página", resposta.text)
        self.url_open("/gz/sign/%s/assinar" % token,
                      data={"aceite": "Ana", "conferido": "1", "percorrido": "1"})
        pedido.signatario_ids.invalidate_recordset()
        self.assertEqual(pedido.signatario_ids.state, "assinado")
        self.assertTrue(pedido.signatario_ids.documento_percorrido)

    def test_documento_solicitado(self):
        # "Li e concordo" marcado: a base pode ter a leitura obrigatória
        # ligada, que recusa antes da checagem que este teste prova.
        pedido, token = self._abrir(anexos_solicitados="Documento com foto")
        resposta = self.url_open("/gz/sign/%s/assinar" % token,
                                 data={"aceite": "Ana", "conferido": "1"})
        self.assertIn("Envie antes de assinar", resposta.text)
        self.url_open("/gz/sign/%s/assinar" % token, data={"aceite": "Ana", "conferido": "1"},
                      files={"anexo_0": ("rg.pdf", base64.b64decode(
                          _pdf("RG")), "application/pdf")})
        signatario = pedido.signatario_ids
        signatario.invalidate_recordset()
        self.assertEqual(signatario.state, "assinado")
        self.assertEqual(signatario.sudo().anexo_ids.description,
                         "Documento com foto")

    def test_link_de_quem_assinou_baixa_o_final(self):
        pedido, token = self._abrir()
        pedido.signatario_ids._gz_registrar_assinatura(aceite="Ana")
        self.assertEqual(pedido.state, "assinado")
        pagina = self.url_open("/gz/sign/%s" % token,
                               headers={"User-Agent": TestPreviaDeLink.NAVEGADOR})
        self.assertIn("Baixar o documento assinado", pagina.text)
        documento = self.url_open("/gz/sign/%s/documento" % token,   # FN2: como navegador
                                  headers={"User-Agent": TestPreviaDeLink.NAVEGADOR})
        self.assertEqual(documento.content,
                         base64.b64decode(pedido.documento_assinado))


@tagged("post_install", "-at_install", "gz_sign_exp")
class TestPreviaDeLink(HttpCase):
    """A pré-visualização do WhatsApp visitava o link: mostrava "Documento
    indisponível" e, com o link já gravado, marcaria "visualizou"."""

    NAVEGADOR = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/128.0 Mobile Safari/537.36")

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        _preparar(self.env)
        self.pedido = _pedido(self.env, [{"nome": "Ana", "email": "a@t.com"}])
        self.pedido.action_enviar()
        self.token = self.pedido.signatario_ids._gz_gerar_token()

    def test_robo_nao_registra_visualizacao(self):
        resposta = self.url_open("/gz/sign/%s" % self.token,
                                 headers={"User-Agent": "WhatsApp/2.24.1 A"})
        self.assertIn("Documento para assinatura", resposta.text)
        self.assertNotIn("Ana", resposta.text)
        signatario = self.pedido.signatario_ids
        signatario.invalidate_recordset()
        self.assertEqual(signatario.state, "pendente")
        self.assertFalse(signatario.aberto_em)

    def test_pessoa_registra_visualizacao(self):
        self.url_open("/gz/sign/%s" % self.token,
                      headers={"User-Agent": self.NAVEGADOR})
        signatario = self.pedido.signatario_ids
        signatario.invalidate_recordset()
        self.assertEqual(signatario.state, "visualizado")

    def test_link_invalido_tem_titulo_neutro(self):
        resposta = self.url_open("/gz/sign/nao-existe",
                                 headers={"User-Agent": self.NAVEGADOR})
        self.assertNotIn("indisponível</title>", resposta.text)
        self.assertIn("Assinatura de documento", resposta.text)
