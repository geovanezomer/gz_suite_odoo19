# -*- coding: utf-8 -*-
"""Configurações da Assinatura — 24/09/2026. Rodar: --test-tags gz_sign_config
"""
import base64
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.gz_sign.models.gz_sign_config import gz_sign_formatar

REQ = "odoo.addons.gz_sign.models.gz_sign_seguranca.GzSignRequestSeguranca"


def _param(env, chave, valor):
    env["ir.config_parameter"].sudo().set_param("gz_sign." + chave, valor)


def _pedido(env, signatarios, **extra):
    vals = {"documento": base64.b64encode(b"%PDF-1.4 config"),
            "documento_nome": "c.pdf", "assunto": "Contrato",
            "signatario_ids": [(0, 0, s) for s in signatarios]}
    vals.update(extra)
    return env["gz.sign.request"].create(vals)


@tagged("post_install", "-at_install", "gz_sign_config")
class TestConfiguracoes(TransactionCase):

    def test_so_whatsapp_envia_o_link_sem_email(self):
        _param(self.env, "link_email", False)
        _param(self.env, "link_whatsapp", "True")
        _param(self.env, "codigo_exigir", False)
        enviados = []
        with patch(REQ + "._gz_whatsapp_configurado", return_value=True), \
                patch(REQ + "._gz_whatsapp_enviar",
                      side_effect=lambda self, tel, txt, orig, **kw:
                      enviados.append(txt) or True, autospec=True):
            pedido = _pedido(self.env, [{"nome": "Ana", "email": "a@t.com",
                                          "telefone": "48999990000"}])
            pedido.action_enviar()
        self.assertEqual(len(enviados), 1)
        self.assertIn("/gz/sign/", enviados[0])
        self.assertIn("Ana", enviados[0])
        self.assertFalse(self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.signer"),
            ("res_id", "in", pedido.signatario_ids.ids)]),
            "E-mail desligado: nada na fila")

    def test_whatsapp_para_todos_e_falha_explicada(self):
        _param(self.env, "link_email", "True")
        _param(self.env, "link_whatsapp", "True")
        _param(self.env, "codigo_exigir", False)
        chamados = []

        def enviar(env, fone, texto, source=None, **_fw1):
            chamados.append(fone)
            if fone.endswith("0003"):
                return {"status": "failed", "error": "numero inexistente"}
            return {"status": "sent"}

        with patch(REQ + "._gz_whatsapp_configurado", return_value=True), \
                patch("odoo.addons.whatsapp_mkt.models.wl_provider."
                      "send_text_safe", side_effect=enviar):
            pedido = _pedido(self.env, [
                {"nome": "A", "email": "a@t.com", "telefone": "48999990001"},
                {"nome": "B", "email": "b@t.com", "telefone": "48999990002"},
                {"nome": "C", "email": "c@t.com", "telefone": "48999990003"}])
            pedido.action_enviar()
        self.assertEqual(len(chamados), 3, "Cada signatário, seu WhatsApp")
        self.assertTrue(pedido.log_ids.filtered(
            lambda l: "WhatsApp NÃO enviado" in (l.notas or "")
            and "numero inexistente" in (l.notas or "")))

    def test_mensagem_com_campo_errado_nao_quebra(self):
        texto = gz_sign_formatar("Oi {nome}, veja {inexistente}", "P",
                                 nome="Ana")
        self.assertEqual(texto, "Oi Ana, veja {inexistente}")
        self.assertEqual(gz_sign_formatar("chave aberta {", "Padrão {nome}",
                                          nome="Ana"), "Padrão Ana")

    def test_validade_padrao_em_dias(self):
        _param(self.env, "validade_dias", "7")
        pedido = _pedido(self.env, [{"nome": "B", "email": "b@t.com"}])
        self.assertEqual(pedido.validade,
                         fields.Date.context_today(pedido)
                         + __import__("datetime").timedelta(days=7))

    def test_codigo_desligado_nas_configuracoes(self):
        _param(self.env, "codigo_exigir", False)
        pedido = _pedido(self.env, [{"nome": "C", "email": "c@t.com"}])
        self.assertFalse(pedido.exigir_codigo)

    def test_copia_ao_concluir_desligada(self):
        _param(self.env, "copia_conclusao", False)
        _param(self.env, "codigo_exigir", False)
        pedido = _pedido(self.env, [{"nome": "D", "email": "d@t.com"}])
        pedido.action_enviar()
        pedido.signatario_ids._gz_registrar_assinatura(aceite="D")
        self.assertEqual(pedido.state, "assinado")
        # Nenhuma CÓPIA ao signatário (e-mail com email_to); notificação a
        # seguidor do pedido é outra coisa (26/09/2026).
        self.assertFalse(self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.request"), ("res_id", "=", pedido.id),
            ("email_to", "!=", False)]))

    def test_cpf_cnpj_validados_pelo_validador_do_contato(self):
        with self.assertRaisesRegex(ValidationError, "inválido"):
            _pedido(self.env, [{"nome": "E", "email": "e@t.com",
                                "documento": "123.456.789-00"}])
        valido = _pedido(self.env, [
            {"nome": "F", "email": "f@t.com", "documento": "529.982.247-25"},
            {"nome": "G", "email": "g@t.com",
             "documento": "11.222.333/0001-81"}])
        self.assertEqual(len(valido.signatario_ids), 2)


@tagged("post_install", "-at_install", "gz_sign_config")
class TestLeituraObrigatoria(HttpCase):

    def test_sem_marcar_leitura_nao_assina(self):
        _param(self.env, "leitura_obrigatoria", "True")
        _param(self.env, "codigo_exigir", False)
        pedido = _pedido(self.env, [{"nome": "H", "email": "h@t.com"}])
        pedido.action_enviar()
        token = pedido.signatario_ids._gz_gerar_token()
        resposta = self.url_open("/gz/sign/%s/assinar" % token,
                                 data={"aceite": "H"})
        self.assertIn("leu o documento", resposta.text)
        pedido.signatario_ids.invalidate_recordset()
        self.assertNotEqual(pedido.signatario_ids.state, "assinado")


@tagged("post_install", "-at_install", "gz_sign_config")
class TestComprovante(TransactionCase):
    """Os três modelos de comprovante montam o PDF final sem quebrar."""

    def _pdf(self, texto):
        import io
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.drawString(100, 750, texto)
        c.save()
        return buf.getvalue()

    def _concluir(self):
        _param(self.env, "codigo_exigir", False)
        _param(self.env, "copia_conclusao", False)
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(self._pdf("Contrato")),
            "documento_nome": "c.pdf", "assunto": "Contrato",
            "signatario_ids": [(0, 0, {"nome": "Ana", "email": "a@t.com"})]})
        pedido.action_enviar()
        pedido.signatario_ids._gz_registrar_assinatura(aceite="Ana")
        return pedido

    def _paginas(self, pedido):
        import io
        try:
            from pypdf import PdfReader
        except ImportError:
            from PyPDF2 import PdfReader
        return len(PdfReader(io.BytesIO(base64.b64decode(
            pedido.documento_assinado))).pages)

    def test_layout_da_empresa(self):
        _param(self.env, "comprovante_modelo", "layout")
        pedido = self._concluir()
        self.assertEqual(self._paginas(pedido), 2,
                         "Documento + comprovante com moldura")

    def test_papel_timbrado_por_baixo(self):
        _param(self.env, "comprovante_modelo", "timbrado")
        self.env.company.sudo().gz_sign_timbrado = base64.b64encode(
            self._pdf("PAPEL TIMBRADO"))
        pedido = self._concluir()
        self.assertEqual(self._paginas(pedido), 2)

    def test_simples(self):
        _param(self.env, "comprovante_modelo", "simples")
        self.assertEqual(self._paginas(self._concluir()), 2)
