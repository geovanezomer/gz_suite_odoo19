# -*- coding: utf-8 -*-
"""FK2 (20/10/2026, pacote 2010c): a câmera guiada no site — o autoatendimento e a página de
documentos por link usam o núcleo do `gz_clinica` (`static/src/js/camera_guiada/`), também com a
webcam do computador; o `<input>` de arquivo fica só como "Enviar arquivo". E o J3-B2: as
gravações parciais do cadastro saem uma por vez.

- **Bundle**: o `web.assets_frontend` traz o núcleo (`("include", "gz_clinica.camera_guiada")`) e
  a integração do site; o MediaPipe continua fora de qualquer bundle; o tour no `web.assets_tests`.
- **Tours** (`static/tests/tours/adesao_camera_tour.js`), com a câmera simulada do `gz_clinica`
  (`canvas.captureStream()`, duas câmeras): moldura de cada modo, frases do público, captura
  automática, prévia sem espelho, câmera lembrada, nada de pedido para fora, zero erro de
  console; o Python confere os arquivos que o servidor gravou (pelas rotas e validações de hoje).

Os testes falham contra a tag base (sem a câmera no site, sem a fila das gravações).
"""
import ast
import base64
import io
import os
import pathlib
import time

from PIL import Image

import odoo.http
import odoo.tests
from odoo.tests import HttpCase, tagged

#: a chave da sessão da tela das fotos (FM2, `controllers/main.py` SESSAO_FOTOS)
SESSAO_FOTOS = "gz_adesao_fotos"
from .test_cadastro_titular import DADOS_TITULAR, _foto, _Pagina

MODULO = pathlib.Path(__file__).resolve().parents[1]
JS = MODULO / "static" / "src" / "js"


def _assets():
    return ast.literal_eval((MODULO / "__manifest__.py").read_text(encoding="utf-8"))["assets"]


def _imagem(valor):
    return Image.open(io.BytesIO(base64.b64decode(valor))).convert("RGB")


def _cor(imagem, fx, fy):
    r, g, b = imagem.getpixel((int(imagem.width * fx), int(imagem.height * fy)))
    if r > 150 and g < 100 and b < 100:
        return "vermelho"
    if b > 150 and r < 100 and g < 100:
        return "azul"
    return "outro(%s,%s,%s)" % (r, g, b)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fk2")
class TestFk2Bundle(odoo.tests.TransactionCase):

    def test_site_carrega_o_nucleo_e_o_mediapipe_fica_fora(self):
        frontend = _assets()["web.assets_frontend"]
        self.assertIn(("include", "gz_clinica.camera_guiada"), frontend)
        self.assertIn("gz_clinica_adesao/static/src/js/gz_adesao_camera.js", frontend)
        self.assertIn("gz_clinica_adesao/static/tests/tours/*.js", _assets()["web.assets_tests"])
        caminhos = [p[0] for p in self.env["ir.asset"]._get_asset_paths("web.assets_frontend", {})]
        for arquivo in ("/gz_clinica/static/src/js/camera_guiada/camera_guiada.js",
                        "/gz_clinica/static/src/css/camera_guiada.css",
                        "/gz_clinica_adesao/static/src/js/gz_adesao_camera.js",
                        "/gz_clinica_adesao/static/src/js/gz_adesao.js"):
            with self.subTest(arquivo=arquivo):
                self.assertTrue(any(p.endswith(arquivo) for p in caminhos))
        self.assertFalse([p for p in caminhos if "/static/lib/mediapipe/" in p])

    def test_o_site_usa_o_nucleo_e_nenhum_input_capture(self):
        integracao = (JS / "gz_adesao_camera.js").read_text(encoding="utf-8")
        self.assertIn('from "@gz_clinica/js/camera_guiada/camera_guiada"', integracao)
        self.assertIn('operador: "publico"', integracao)
        adesao = (JS / "gz_adesao.js").read_text(encoding="utf-8")
        self.assertIn('from "@gz_clinica_adesao/js/gz_adesao_camera"', adesao)
        # o `<input capture>` saiu: a câmera é a do núcleo; o arquivo é só "Enviar arquivo"
        self.assertNotIn('"capture"', adesao)
        # nenhum endereço de fora no código novo (só o namespace do SVG no núcleo)
        self.assertNotRegex(integracao, r"https?://")


class _CameraSite(_Pagina):
    """A sessão do autoatendimento (feita por RPC, com o WhatsApp simulado) vai para o navegador
    do tour: `browser_js` abre uma sessão nova, e o `authenticate` dela recebe a nossa."""

    _sessao_navegador = None

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        # Ambiente de teste: o filestore copiado do modelo (`clin_w*`) não tem os arquivos de
        # alguns bundles já compilados; servido assim, o JS do site quebra antes do tour. Sem o
        # anexo, o Odoo compila o bundle de novo (em ambiente são, nada é apagado).
        # O mesmo com o logo e o ícone do site (sem o arquivo, a página pede e leva 500).
        anexos = self.env["ir.attachment"].sudo().search(
            ["|", ("url", "=like", "/web/assets/%"), "&", ("res_field", "!=", False),
             ("res_model", "in", ["website", "res.company", "res.partner"])])
        anexos.filtered(lambda a: a.store_fname
                        and not os.path.exists(a._full_path(a.store_fname))).unlink()

    def authenticate(self, user, password, *, browser=None, session_extra=None):
        if browser is not None and self._sessao_navegador:
            session_extra = dict(session_extra or {}, **self._sessao_navegador)
        return super().authenticate(user, password, browser=browser, session_extra=session_extra)

    def _sessao_do_opener(self):
        sid = [c.value for c in self.opener.cookies if c.name == "session_id"][-1]
        sessao = odoo.http.root.session_store.get(sid)
        return {chave: sessao[chave] for chave in sessao if chave.startswith("gz_adesao")}

    def _conferir_documento(self, valor):
        imagem = _imagem(valor)
        self.assertGreaterEqual(imagem.width, 1600)
        self.assertAlmostEqual(imagem.width / imagem.height, 85.6 / 54, delta=0.05)
        # sem espelho: a faixa vermelha à esquerda, a azul à direita
        self.assertEqual((_cor(imagem, 0.15, 0.4), _cor(imagem, 0.85, 0.4)), ("vermelho", "azul"))

    def _conferir_selfie(self, valor):
        imagem = _imagem(valor)
        self.assertEqual(imagem.size, (1080, 1080))
        self.assertEqual((_cor(imagem, 0.06, 0.5), _cor(imagem, 0.94, 0.5)), ("vermelho", "azul"))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fk2")
class TestFk2CameraAutoatendimento(_CameraSite, HttpCase):

    @odoo.tests.no_retry
    def test_tour_camera_guiada_no_autoatendimento(self):
        # FM2 (2110a): as fotos vêm DEPOIS do envio (e da assinatura), na tela das fotos; a
        # selfie só com a chave da unidade (ligada aqui para a câmera do rosto).
        self.unidade.gz_adesao_pedir_selfie = True
        self._ate_o_formulario()
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR),
                                  documentos_depois=True)["ok"])
        self.assertTrue(self._rpc("/adesao/api/enviar", dependentes=[], revisar=True)["ok"])
        adesao = self._adesao()
        self._sessao_navegador = {SESSAO_FOTOS: {"id": adesao.id, "ate": time.time() + 3600}}
        self.start_tour("/adesao", "gz_adesao_camera_site", timeout=240)

        adesao.invalidate_recordset()
        self.assertEqual(adesao.tipo_documento, "rg")
        self.assertIn(adesao.estado, ("aguardando_assinatura", "pendente"))
        self.assertEqual(adesao.docs_escolha, "agora")
        self.assertEqual(adesao.t_uc, "123456789")
        # conta de luz: o recorte A4 em pé, ≥ 1600 px, sem espelho
        conta = _imagem(adesao.foto_conta)
        self.assertGreaterEqual(conta.height, 1600)
        self.assertAlmostEqual(conta.width / conta.height, 210 / 297, delta=0.03)
        self.assertEqual((_cor(conta, 0.15, 0.3), _cor(conta, 0.85, 0.3)), ("vermelho", "azul"))
        self.assertEqual(adesao.foto_conta_tipo, "imagem")
        self._conferir_documento(adesao.foto_documento)
        self._conferir_documento(adesao.foto_documento_verso)
        self._conferir_selfie(adesao.foto_selfie)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fk2")
class TestFk2CameraPaginaDocumentos(_CameraSite, HttpCase):

    @odoo.tests.no_retry
    def test_tour_camera_guiada_na_pagina_de_documentos(self):
        self.unidade.gz_adesao_pedir_selfie = True        # FM2: a selfie só com a chave
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, foto_conta=_foto()),
                  documentos_depois=True)
        self.assertTrue(self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)["ok"])
        adesao = self._adesao()
        link = adesao._gz_link_documentos(["foto_documento", "foto_selfie"])
        caminho = link[link.index("/adesao/documentos/"):]
        self.start_tour(caminho, "gz_adesao_camera_documentos", timeout=240)

        adesao.invalidate_recordset()
        self.assertEqual(adesao.tipo_documento, "cnh")
        self._conferir_documento(adesao.foto_documento)
        self._conferir_selfie(adesao.foto_selfie)
        self.assertFalse(adesao.docs_pedidos)
        self.assertFalse(adesao.documentos_pendentes)
