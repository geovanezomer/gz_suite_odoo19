# -*- coding: utf-8 -*-
"""Câmera e documentos básicos (2010c, FJ2; `decisao_j2.md`).

* PDF na conta de luz e no documento (CNH digital, identidade digital), reconhecido pela assinatura;
  a selfie só foto; `.pdf` que não é PDF, PDF com senha, corrompido ou com páginas demais: recusados
  com a frase certa; o tipo do arquivo gravado e o PDF no visualizador de PDF da conferência.
* O tipo do documento (CNH, RG, CIN): RG pede o verso; CNH e CIN só a frente; o pedido de antes,
  sem tipo, não fica devendo verso; a página de documentos pergunta o tipo e a secretária pede o
  verso pelo "Pedir documento".
* A foto gravada sai sem EXIF (GPS, aparelho), na orientação certa, mesmo pela página de
  documentos; HEIC recusado com a frase que diz o que fazer.
* A captura interna (gz_clinica): os testes Hoot registrados no bundle de testes do Odoo 19.

Os testes falham contra a tag `i2`."""
import ast
import base64
import io
import pathlib
import re

from PIL import Image

from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged
from odoo.tools.pdf import PdfFileWriter

from .test_cadastro_titular import DADOS_TITULAR, NAVEGADOR, _foto, _Pagina
from .termo_assinado import simular_termo_assinado

FRASE_HEIC = "O formato da foto do iPhone não abriu aqui; tire a foto pela câmera desta página."


def _pdf(paginas=1, senha=None):
    escritor = PdfFileWriter()
    for _i in range(paginas):
        escritor.add_blank_page(200, 300)
    if senha:
        escritor.encrypt(user_password=senha, owner_password="dono-" + senha,
                         algorithm="AES-128")
    saida = io.BytesIO()
    escritor.write(saida)
    return saida.getvalue()


def _dado(bruto, tipo="application/pdf"):
    return "data:%s;base64,%s" % (tipo, base64.b64encode(bruto).decode())


def _jpeg_com_exif(orientacao=6):
    """2×1: esquerda vermelha, direita azul; EXIF com GPS, aparelho e a orientação (6 = o
    celular de pé: girar 90° no sentido horário para ver certo)."""
    imagem = Image.new("RGB", (40, 20), (255, 0, 0))
    imagem.paste((0, 0, 255), (20, 0, 40, 20))
    exif = Image.Exif()
    exif[0x0112] = orientacao
    exif[0x010F] = "Apple"
    exif[0x0110] = "iPhone 15 Pro"
    exif[0x8825] = {1: "S", 2: (28.0, 33.0, 0.0), 3: "W", 4: (49.0, 18.0, 0.0)}
    saida = io.BytesIO()
    imagem.save(saida, format="JPEG", quality=95, exif=exif.tobytes())
    return saida.getvalue()


def _heic():
    return (24).to_bytes(4, "big") + b"ftypheic" + b"\0\0\0\0" + b"mif1heic" + b"\0" * 200


@tagged("post_install", "-at_install", "gz_adesao", "gz_up_fj2")
class TestFj2Documentos(_Pagina, HttpCase):

    def _ao_cadastro(self):
        self._ate_o_formulario()
        return self._adesao()

    def _parcial(self, **dados):
        return self._rpc("/adesao/api/titular_parcial", dados=dados)

    # ── PDF ───────────────────────────────────────────────────────────
    def test_pdf_valido_aceito_na_conta_e_no_documento(self):
        adesao = self._ao_cadastro()
        pdf = _pdf()
        self.assertTrue(self._parcial(foto_conta=_dado(pdf))["ok"])
        self.assertTrue(self._parcial(foto_documento=_dado(pdf), tipo_documento="cnh")["ok"])
        adesao.invalidate_recordset()
        self.assertEqual(base64.b64decode(adesao.foto_conta), pdf, "o PDF é gravado como chegou")
        self.assertEqual(base64.b64decode(adesao.foto_documento), pdf)
        self.assertEqual(adesao.foto_conta_tipo, "pdf")
        self.assertEqual(adesao.foto_documento_tipo, "pdf")
        self.assertEqual(adesao.tipo_documento, "cnh")
        # A foto continua imagem.
        self.assertTrue(self._parcial(foto_conta=_foto())["ok"])
        adesao.invalidate_recordset()
        self.assertEqual(adesao.foto_conta_tipo, "imagem")

    def test_pdf_na_selfie_e_no_verso_recusado(self):
        adesao = self._ao_cadastro()
        r = self._parcial(foto_selfie=_dado(_pdf()))
        self.assertFalse(r["ok"])
        self.assertIn("como foto", r["erro"])
        r = self._parcial(foto_documento_verso=_dado(_pdf()))
        self.assertFalse(r["ok"])
        adesao.invalidate_recordset()
        self.assertFalse(adesao.foto_selfie or adesao.foto_documento_verso)

    def test_arquivo_pdf_que_nao_e_pdf_recusado(self):
        adesao = self._ao_cadastro()
        r = self._parcial(foto_conta=_dado(b"<html>isto nao e um PDF</html>"))
        self.assertFalse(r["ok"])
        self.assertIn("como foto ou PDF", r["erro"])
        # A extensão não decide: na página de documentos, "conta.pdf" sem a assinatura %PDF-.
        with self.assertRaisesRegex(UserError, "como foto ou PDF"):
            adesao._gz_gravar_documentos(["foto_conta"],
                                         {"foto_conta": base64.b64encode(b"GIF89a falso")})
        adesao.invalidate_recordset()
        self.assertFalse(adesao.foto_conta)

    def test_pdf_com_senha_corrompido_ou_comprido_recusado(self):
        adesao = self._ao_cadastro()
        r = self._parcial(foto_conta=_dado(_pdf(senha="1234")))
        self.assertFalse(r["ok"])
        self.assertIn("protegido por senha", r["erro"])
        r = self._parcial(foto_documento=_dado(b"%PDF-1.4 cortado no meio"))
        self.assertFalse(r["ok"])
        self.assertIn("danificado", r["erro"])
        r = self._parcial(foto_conta=_dado(_pdf(paginas=11)))
        self.assertFalse(r["ok"])
        self.assertIn("páginas demais", r["erro"])
        adesao.invalidate_recordset()
        self.assertFalse(adesao.foto_conta or adesao.foto_documento)

    def test_pdf_na_conferencia(self):
        """O PDF no visualizador de PDF do Odoo 19 (`pdf_viewer`), a imagem no `image` — o nó
        certo pelo tipo do arquivo; frente e verso do documento com o tipo."""
        arch = self.env["gz.clinica.adesao"].get_views([(False, "form")])["views"]["form"]["arch"]
        for campo in ("foto_conta", "foto_documento"):
            self.assertRegex(arch, r'name="%s"[^>]*widget="pdf_viewer"[^>]*invisible="%s_tipo != '
                                   r"'pdf'\"" % (campo, campo))
            self.assertRegex(arch, r'name="%s"[^>]*widget="image"[^>]*invisible="%s_tipo == '
                                   r"'pdf'\"" % (campo, campo))
        self.assertIn('name="foto_documento_verso"', arch)
        self.assertIn('name="tipo_documento"', arch)
        adesao = self._ao_cadastro()
        pdf = _pdf()
        self._parcial(foto_conta=_dado(pdf))
        # A conferência abre o pedido na empresa dele (regra por empresa).
        self.env.ref("base.user_admin").write({"company_ids": [(4, self.unidade.id)]})
        self.authenticate("admin", "admin")
        self.opener.cookies.set("cids", str(self.unidade.id))
        resposta = self.url_open("/web/content?model=gz.clinica.adesao&field=foto_conta&id=%s"
                                 % adesao.id)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.headers["Content-Type"].split(";")[0], "application/pdf")
        self.assertEqual(resposta.content, pdf)

    # ── Tipo do documento e verso ─────────────────────────────────────
    def test_rg_sem_verso_fica_pendente(self):
        adesao = self._ao_cadastro()
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(),
                     foto_selfie=_foto(), tipo_documento="rg")
        r = self._rpc("/adesao/api/titular", dados=dados)
        self.assertFalse(r["ok"], "RG sem o verso não completa o envio")
        self.assertIn("verso do RG", r["erro"])
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dados, documentos_depois=True)["ok"])
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        adesao.invalidate_recordset()
        self.assertEqual(adesao.tipo_documento, "rg")
        self.assertTrue(adesao.documentos_pendentes)
        self.assertEqual(adesao._gz_fotos_faltando(), ["foto_documento_verso"])
        self.assertIn("a foto do verso do RG", adesao._gz_faltam_documentos())
        adesao.write({"estado": "pendente", "contrato_id": False})
        simular_termo_assinado(adesao)   # Q59: aprova com o termo assinado
        with self.assertRaisesRegex(UserError, "verso do RG"):
            adesao.action_aprovar()
        # Com o verso, completo.
        adesao._gz_gravar_documentos(adesao._gz_tela_documentos_pedidos(),
                                     {"foto_documento_verso": _foto()})
        self.assertFalse(adesao.documentos_pendentes)
        self.assertEqual(adesao._gz_fotos_faltando(), [])

    def test_cnh_so_com_a_frente_fica_completa(self):
        adesao = self._ao_cadastro()
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_dado(_pdf()),
                     foto_selfie=_foto(), tipo_documento="cnh")
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dados)["ok"])
        self.assertTrue(self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)["ok"])
        adesao.invalidate_recordset()
        self.assertFalse(adesao.documentos_pendentes)
        self.assertEqual(adesao._gz_fotos_faltando(), [])
        adesao.write({"estado": "pendente", "contrato_id": False})
        simular_termo_assinado(adesao)   # Q59: aprova com o termo assinado
        adesao.action_aprovar()
        self.assertTrue(adesao.titular_id.is_paciente, "aprovado: o verso não foi exigido")

    def test_pedido_de_antes_sem_tipo_nao_fica_devendo_verso(self):
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "estado": "pendente", "cpf": "39053344705",
            "convenio_id": self.coop.id, "company_id": self.unidade.id,
            "t_nome": "Carlos Pereira Dias", "foto_conta": _foto().split(",")[1],
            "foto_documento": _foto().split(",")[1], "foto_selfie": _foto().split(",")[1]})
        self.assertFalse(adesao.tipo_documento)
        self.assertEqual(adesao._gz_fotos_faltando(), [])
        self.assertEqual(adesao._gz_faltam_documentos(), [])
        self.assertEqual(adesao._gz_tela_documentos_pedidos(), [])
        # O lembrete de documentos (rotina) não pega o pedido de antes.
        self.assertFalse(self.env["gz.clinica.adesao"].sudo().search([
            ("id", "=", adesao.id), ("tipo_documento", "=", "rg"),
            ("foto_documento_verso", "=", False)]))

    def test_pagina_de_documentos_pergunta_o_tipo_e_pede_o_verso_do_rg(self):
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, foto_conta=_foto(),
                                                    foto_selfie=_foto()), documentos_depois=True)
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        adesao = self._adesao()
        token = adesao._gz_link_documentos(["foto_documento"]).rsplit("/", 1)[1]
        caminho = "/adesao/documentos/%s/%s" % (adesao.id, token)
        pagina = self.url_open(caminho, headers=NAVEGADOR)
        self.assertIn("Qual é o documento?", pagina.text)
        for valor in ("cnh", "rg", "cin"):
            self.assertIn('value="%s"' % valor, pagina.text)
        self.assertIn('accept="image/*,application/pdf"', pagina.text)
        self.assertIn("Foto do documento, ou o PDF da CNH digital ou da identidade digital",
                      pagina.text)
        self.assertIn("Foto do verso do RG (só se o documento for RG)", pagina.text)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', pagina.text).group(1)
        jpeg = base64.b64decode(_foto().split(",", 1)[1])
        resposta = self.url_open(caminho, data={"csrf_token": csrf, "tipo_documento": "rg"},
                                 headers=NAVEGADOR,
                                 files={"foto_documento": ("rg.jpg", jpeg, "image/jpeg")})
        self.assertIn("Envie o que falta", resposta.text)
        adesao.invalidate_recordset()
        self.assertEqual(adesao.tipo_documento, "rg")
        self.assertEqual(adesao.docs_pedidos, "foto_documento_verso")
        self.assertTrue(adesao.documentos_pendentes)
        self.assertIn('name="foto_documento_verso"', resposta.text, "a página pede o verso")
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', resposta.text).group(1)
        fim = self.url_open(caminho, data={"csrf_token": csrf}, headers=NAVEGADOR,
                            files={"foto_documento_verso": ("verso.jpg", jpeg, "image/jpeg")})
        self.assertIn("Recebemos os seus documentos", fim.text)
        adesao.invalidate_recordset()
        self.assertFalse(adesao.documentos_pendentes)
        self.assertTrue(adesao.foto_documento_verso)

    def test_pagina_de_documentos_aceita_o_pdf_da_cnh(self):
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, foto_conta=_foto(),
                                                    foto_selfie=_foto()), documentos_depois=True)
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        adesao = self._adesao()
        token = adesao._gz_link_documentos(["foto_documento"]).rsplit("/", 1)[1]
        caminho = "/adesao/documentos/%s/%s" % (adesao.id, token)
        pagina = self.url_open(caminho, headers=NAVEGADOR)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', pagina.text).group(1)
        pdf = _pdf()
        fim = self.url_open(caminho, data={"csrf_token": csrf, "tipo_documento": "cnh"},
                            headers=NAVEGADOR,
                            files={"foto_documento": ("cnh-digital.pdf", pdf, "application/pdf")})
        self.assertIn("Recebemos os seus documentos", fim.text)
        adesao.invalidate_recordset()
        self.assertEqual(base64.b64decode(adesao.foto_documento), pdf)
        self.assertEqual(adesao.foto_documento_tipo, "pdf")
        self.assertEqual(adesao.tipo_documento, "cnh")
        self.assertFalse(adesao.documentos_pendentes)

    def test_secretaria_pede_o_verso_pelo_pedir_documento(self):
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular", dados=dict(
            DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(), foto_selfie=_foto(),
            tipo_documento="rg"), documentos_depois=True)
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        adesao = self._adesao()
        assistente = self.env["gz.clinica.adesao.pedir.documento"].with_context(
            active_id=adesao.id).create({})
        self.assertTrue(assistente.verso, "o verso que falta já vem marcado")
        self.assertFalse(assistente.conta or assistente.documento or assistente.selfie)
        assistente.action_enviar()
        self.assertEqual(adesao.docs_pedidos, "foto_documento_verso")
        self._rodar_fila()
        texto = self._textos("/adesao/documentos/")[-1]
        self.assertIn("verso do RG", texto)
        caminho = "/adesao/documentos/" + texto.split("/adesao/documentos/")[1].split()[0]
        pagina = self.url_open(caminho, headers=NAVEGADOR)
        self.assertIn('name="foto_documento_verso"', pagina.text)
        self.assertNotIn('name="tipo_documento"', pagina.text, "só o verso: sem perguntar o tipo")

    # ── Metadados e HEIC ──────────────────────────────────────────────
    def test_exif_removido_e_orientacao_certa(self):
        """Pela página de documentos (o arquivo original do celular, sem redução no aparelho)."""
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, foto_documento=_foto(),
                                                    foto_selfie=_foto(), tipo_documento="cnh"),
                  documentos_depois=True)
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        adesao = self._adesao()
        original = _jpeg_com_exif()
        self.assertIn(b"iPhone 15 Pro", original)
        adesao._gz_gravar_documentos(["foto_conta"], {"foto_conta": base64.b64encode(original)})
        gravado = base64.b64decode(adesao.foto_conta)
        self.assertNotIn(b"iPhone 15 Pro", gravado)
        self.assertNotIn(b"Exif", gravado)
        imagem = Image.open(io.BytesIO(gravado))
        self.assertFalse(dict(imagem.getexif()), "sem EXIF: nem GPS, nem aparelho")
        self.assertEqual(imagem.size, (20, 40), "a orientação do EXIF foi aplicada (de pé)")
        topo, base = imagem.convert("RGB").getpixel((10, 5)), imagem.convert("RGB").getpixel((10, 35))
        self.assertGreater(topo[0], 200, "orientação 6: a esquerda (vermelha) vai para cima")
        self.assertGreater(base[2], 200)
        # PNG com texto e sem rotação: sai sem os textos, igual em pixels.
        from PIL import PngImagePlugin
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "GPS -28.55 -49.30")
        saida = io.BytesIO()
        Image.new("RGB", (8, 8), (10, 200, 10)).save(saida, format="PNG", pnginfo=info)
        valor = adesao._gz_foto_valida(base64.b64encode(saida.getvalue()), "a selfie")
        self.assertNotIn(b"GPS", base64.b64decode(valor))

    def test_heic_recusado_com_a_frase(self):
        adesao = self._ao_cadastro()
        r = self._parcial(foto_selfie=_dado(_heic(), "image/heic"))
        self.assertFalse(r["ok"])
        self.assertEqual(r["erro"], FRASE_HEIC)
        with self.assertRaisesRegex(UserError, re.escape(FRASE_HEIC)):
            adesao._gz_gravar_documentos(["foto_documento"],
                                         {"foto_documento": base64.b64encode(_heic())})

    # ── A captura interna (gz_clinica): Hoot no bundle de testes ──────
    def test_testes_hoot_da_captura_no_bundle(self):
        manifesto = pathlib.Path(__file__).parents[2] / "gz_clinica" / "__manifest__.py"
        assets = ast.literal_eval(manifesto.read_text(encoding="utf-8"))["assets"]
        self.assertIn("gz_clinica/static/tests/*.test.js", assets.get("web.assets_unit_tests", []))
        self.assertIn("gz_clinica/static/src/js/captura_foto/captura_util.js",
                      assets["web.assets_backend"])
        teste = manifesto.parent / "static" / "tests" / "captura_foto.test.js"
        self.assertTrue(teste.exists())
