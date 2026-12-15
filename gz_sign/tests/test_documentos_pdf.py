# -*- coding: utf-8 -*-
"""PDFs de contratos e assinatura (26/09/2026). Rodar: --test-tags gz_sign_pdf

Molde único: faixa com empresa e CNPJ em texto (sem logo e endereço),
rodapé com os dados da empresa e o número do contrato em todas as
páginas — inclusive no comprovante anexado ao documento assinado."""
import base64
import io

from odoo.tests import TransactionCase, tagged

from .test_configuracoes import _param


def _texto_pdf(conteudo):
    try:
        from pypdf import PdfReader
    except ImportError:
        from PyPDF2 import PdfReader
    return "\n".join(p.extract_text() or "" for p in PdfReader(
        io.BytesIO(conteudo)).pages)


@tagged("post_install", "-at_install", "gz_sign_pdf")
class TestDocumentosPdf(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        # Sem validar o CNPJ: o teste é do FORMATADOR. A empresa de teste
        # pode ser de outro país, e o base_vat recusaria.
        cls.empresa = cls.env.company.with_context(no_vat_validation=True)
        cls.empresa.write({"vat": "29979661000192", "phone": "+55 48 3333-0000",
                           "website": "https://convsul.com.br/",
                           "email": "contato@convsul.com.br"})

    def test_cnpj_formatado(self):
        self.assertEqual(self.empresa.gz_cnpj_formatado(), "29.979.661/0001-92")
        self.empresa.write({"vat": "123"})
        self.assertEqual(self.empresa.gz_cnpj_formatado(), "123",
                         "Fora do padrão: devolve como está")

    def test_linha_do_rodape(self):
        linha = self.empresa.gz_rodape_documento()
        for trecho in (self.empresa.name, "CNPJ 29.979.661/0001-92",
                       "+55 48 3333-0000", "convsul.com.br",
                       "contato@convsul.com.br"):
            self.assertIn(trecho, linha)
        self.assertNotIn("https://", linha)
        self.empresa.phone = False
        self.assertNotIn(" ·  · ", self.empresa.gz_rodape_documento(),
                         "Dado vazio some, sem separador sobrando")

    def _pdf_simples(self, texto):
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.drawString(100, 750, texto)
        c.save()
        return buf.getvalue()

    def test_comprovante_tem_faixa_e_rodape_padrao(self):
        _param(self.env, "comprovante_modelo", "layout")
        _param(self.env, "codigo_exigir", False)
        _param(self.env, "copia_conclusao", False)
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(self._pdf_simples("Contrato")),
            "documento_nome": "c.pdf", "assunto": "Contrato",
            "company_id": self.empresa.id,
            "signatario_ids": [(0, 0, {"nome": "Ana", "email": "a@t.com"})]})
        pedido.action_enviar()
        pedido.signatario_ids._gz_registrar_assinatura(aceite="Ana")
        texto = _texto_pdf(base64.b64decode(pedido.documento_assinado))
        self.assertIn("CNPJ 29.979.661/0001-92", texto)
        self.assertIn(pedido.name, texto, "Número no rodapé do comprovante")
        self.assertIn("Comprovante", texto)

    def test_molde_tem_faixa_rodape_e_artigo(self):
        """O molde em si, sem depender de haver documento assinado no
        período (o relatório do Cofre recusa período vazio)."""
        html = self.env["ir.qweb"]._render("gz_sign.gz_documento_layout", {
            "empresa": self.empresa, "rotulo": "Teste",
            "referencia": "REF/2026/0001", "doc": self.empresa, "o": None})
        html = html.decode() if isinstance(html, bytes) else str(html)
        self.assertIn('class="article"', html)
        self.assertIn("REF/2026/0001", html)
        self.assertIn("gz-faixa", html)
        self.assertIn("29.979.661/0001-92", html)
        self.assertIn('class="footer"', html)
