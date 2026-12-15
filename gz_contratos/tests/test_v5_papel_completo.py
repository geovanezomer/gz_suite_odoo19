# -*- coding: utf-8 -*-
"""V5-PDF (10/11/2026, decisão do dono): o termo assinado em PAPEL sai como o eletrônico — o termo
COMPLETO (todas as páginas, cláusulas e termos) e, no lugar da folha de assinatura, a imagem do papel
assinado (a última página = o comprovante). Vale para todo PDF do termo em papel: o
`_gz_documento_final()` (2ª via, pacote do relatório, arquivo diário, conferência, cópia ao
associado) devolve esse PDF; o arquivo anexado continua guardado como veio (`papel_documento`).

Falham no código anterior (a53e3c2): o documento final do papel era a foto/PDF anexado sozinho
(`image/jpeg`, 1 página, sem o texto do termo)."""
import base64
import io

from PIL import Image

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools.pdf import PdfFileReader

from odoo.addons.gz_sign.tests.test_e1_selo_por_empresa import gz_pdf_teste

from .test_fr9_papel import CPF


def termo_pdf(paginas):
    """Um termo de `paginas` páginas, cada uma com "CLAUSULA <n>" legível."""
    from reportlab.pdfgen import canvas
    saida = io.BytesIO()
    folha = canvas.Canvas(saida, pageCompression=0)
    for numero in range(1, paginas + 1):
        folha.drawString(72, 760, "CLAUSULA %d do termo" % numero)
        folha.showPage()
    folha.save()
    return saida.getvalue()


def foto(formato="JPEG", tamanho=(37, 53)):
    saida = io.BytesIO()
    Image.new("RGB", tamanho, (200, 190, 180)).save(saida, format=formato)
    return saida.getvalue()


def paginas_do(conteudo_b64):
    return PdfFileReader(io.BytesIO(base64.b64decode(conteudo_b64)), strict=False).pages


def imagens_da(pagina):
    """[(largura, altura)] das imagens desenhadas na página (XObject /Image)."""
    recursos = pagina["/Resources"].get_object()
    objetos = recursos.get("/XObject")
    if not objetos:
        return []
    objetos = objetos.get_object()
    tamanhos = []
    for nome in objetos:
        objeto = objetos[nome].get_object()
        if objeto.get("/Subtype") == "/Image":
            tamanhos.append((int(objeto["/Width"]), int(objeto["/Height"])))
    return tamanhos


@tagged("post_install", "-at_install", "gz_contratos", "gz_v5_pdf")
class TestV5PapelCompleto(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tipo = cls.env["gz.contrato.tipo"].create(
            {"name": "Termo V5", "codigo": "TV5", "empresa_assina": False})
        modelo = cls.env["gz.contrato.modelo"].create({"name": "Termo V5", "tipo_id": cls.tipo.id})
        versao = cls.env["gz.contrato.modelo.versao"].create(
            {"modelo_id": modelo.id, "corpo": "<p>Termo de {{ contratante.nome }}.</p>"})
        versao.action_publicar()
        cls.tipo.modelo_id = modelo
        cls.usuario = new_test_user(
            cls.env, login="v5_pdf_contratos_u",
            groups="base.group_user,gz_contratos.group_gz_contrato_user,gz_sign.group_gz_sign_user")

    def _contrato(self):
        return self.env["gz.contrato"].create({
            "tipo_id": self.tipo.id, "parte_ids": [(0, 0, {
                "papel": "contratante", "nome": "Paula Papel", "documento": CPF,
                "email": "paula.v5@example.com"})]})

    def _gerado(self, paginas=3):
        contrato = self._contrato()
        contrato._gz_interno().write({"estado": "gerado",
                                      "pdf": base64.b64encode(termo_pdf(paginas)),
                                      "pdf_nome": "termo.pdf"})
        return contrato

    def _confere_termo_completo(self, final, paginas_termo, total):
        self.assertEqual(final["meio"], "papel")
        self.assertEqual(final["mimetype"], "application/pdf")
        self.assertTrue(final["nome"].endswith(".pdf"), final["nome"])
        paginas = paginas_do(final["conteudo"])
        self.assertEqual(len(paginas), total)
        for numero in range(paginas_termo):
            self.assertIn("CLAUSULA %d" % (numero + 1), paginas[numero].extract_text(),
                          "a página %d é a do termo" % (numero + 1))
        return paginas

    def test_foto_vira_a_ultima_pagina_do_termo_completo(self):
        contrato = self._gerado(3)
        bruto = foto("JPEG", (37, 53))
        contrato.sudo()._gz_assinar_em_papel(bruto, "folha.jpg")
        final = contrato._gz_documento_final()
        paginas = self._confere_termo_completo(final, 3, 4)
        # a última página: a imagem do papel (o comprovante), no lugar da folha de assinatura
        self.assertEqual(imagens_da(paginas[-1]), [(37, 53)])
        self.assertNotIn("CLAUSULA", paginas[-1].extract_text())
        self.assertIn(contrato.name, paginas[-1].extract_text())
        for pagina in paginas[:-1]:
            self.assertEqual(imagens_da(pagina), [])
        # o anexado continua guardado como veio (a prova)
        self.assertEqual(base64.b64decode(contrato.papel_documento), bruto)
        self.assertEqual(contrato.papel_mimetype, "image/jpeg")
        # montado uma vez, ao anexar (o mesmo PDF em toda saída)
        self.assertTrue(contrato.papel_pdf)
        self.assertEqual(contrato._gz_documento_final()["conteudo"], final["conteudo"])

    def test_png_e_foto_deitada(self):
        contrato = self._gerado(2)
        contrato.sudo()._gz_assinar_em_papel(foto("PNG", (90, 40)), "folha.png")
        paginas = self._confere_termo_completo(contrato._gz_documento_final(), 2, 3)
        self.assertEqual(imagens_da(paginas[-1]), [(90, 40)])

    def test_papel_em_pdf_entra_no_fim_inteiro(self):
        contrato = self._gerado(2)
        contrato.sudo()._gz_assinar_em_papel(gz_pdf_teste("PAPEL ESCANEADO assinado"), "scan.pdf")
        paginas = self._confere_termo_completo(contrato._gz_documento_final(), 2, 3)
        self.assertIn("PAPEL ESCANEADO", paginas[-1].extract_text())

    def test_assinado_antes_sem_o_pdf_completo_monta_na_hora(self):
        """O papel anexado antes do V5 (sem `papel_pdf`): o PDF completo sai do mesmo jeito."""
        contrato = self._gerado(2)
        contrato.sudo()._gz_assinar_em_papel(foto(), "folha.jpg")
        contrato._gz_interno().write({"papel_pdf": False})
        paginas = self._confere_termo_completo(contrato._gz_documento_final(), 2, 3)
        self.assertEqual(imagens_da(paginas[-1]), [(37, 53)])

    def test_sem_o_texto_do_termo_vai_o_papel_como_veio(self):
        """Termo sem o PDF gerado (anexado direto do rascunho): nada pela metade — o papel."""
        contrato = self._contrato()
        bruto = foto()
        contrato.sudo()._gz_assinar_em_papel(bruto, "folha.jpg")
        final = contrato._gz_documento_final()
        self.assertEqual(final["mimetype"], "image/jpeg")
        self.assertEqual(base64.b64decode(final["conteudo"]), bruto)

    def test_pdf_completo_e_do_servidor(self):
        contrato = self._contrato().with_user(self.usuario)
        with self.assertRaises(UserError):
            contrato.write({"papel_pdf": base64.b64encode(termo_pdf(1))})
