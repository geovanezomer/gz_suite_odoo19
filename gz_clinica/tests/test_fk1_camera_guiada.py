# -*- coding: utf-8 -*-
"""FK1 (20/10/2026, pacote 2010c): o núcleo da câmera guiada e a ação interna que o usa.

- **Hoot** (`static/tests/camera_guiada.test.js` e `captura_foto.test.js`, suíte `@gz_clinica`):
  as funções puras (EAR, nitidez, luz, reflexo, moldura, câmera por modo, verde por 1 s com relógio
  simulado, nada espelhado, recorte), o núcleo com a câmera simulada e a ação (contrato
  `{res_model, res_id, field, modo, metodo?}`: com `metodo`, `orm.call` e nenhum `write`).
- **Tour** (`static/tests/tours/camera_guiada_tour.js`) no backend, com `getUserMedia`/
  `enumerateDevices` trocados por `canvas.captureStream()` e duas câmeras: moldura, "Segure firme"
  com o borrado, captura automática com o nítido, prévia sem espelho, arquivo gravado, câmera
  lembrada na segunda abertura, o MediaPipe vendorizado carregado SÓ no rosto (sem CDN, sem pedido
  para fora) e zero erro de console.
- **Vendorizado**: os arquivos do MediaPipe batem com o sha256 do README, com a LICENSE; nenhum
  bundle carrega o MediaPipe (só o `import()` do modo rosto).
"""
import ast
import base64
import hashlib
import io
import pathlib
import re

from PIL import Image

import odoo.tests
from odoo.tests import HttpCase, tagged

MODULO = pathlib.Path(__file__).resolve().parents[1]
MANIFESTO = MODULO / "__manifest__.py"
MEDIAPIPE = MODULO / "static" / "lib" / "mediapipe"
TESTES_HOOT = "gz_clinica/static/tests/*.test.js"
PACIENTE_ROSTO = "Tour Câmera Guiada Rosto"
PACIENTE_DOCUMENTO = "Tour Câmera Guiada Documento"


def _assets():
    return ast.literal_eval(MANIFESTO.read_text(encoding="utf-8"))["assets"]


def _hoot_hash(texto):
    """O mesmo hash do HOOTCommon._generate_hash (web/tests/test_js.py)."""
    valor = 0
    for letra in texto:
        valor = (valor << 5) - valor + ord(letra)
        valor &= 0xFFFFFFFF
    return f"{valor:08x}"


def _hoot_erro(mensagem):
    # A regra do web.tests.test_js.unit_test_error_checker.
    return "[HOOT]" not in mensagem


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fk1")
class TestFk1Vendorizado(odoo.tests.TransactionCase):

    def test_arquivos_do_mediapipe_batem_com_o_readme(self):
        leia = (MEDIAPIPE / "README.md").read_text(encoding="utf-8")
        esperados = dict(re.findall(r"\| `([\w.]+)` \|[^\n]*\| `([0-9a-f]{64})` \|", leia))
        self.assertEqual(
            set(esperados),
            {"vision_bundle.mjs", "vision_wasm_internal.js", "vision_wasm_internal.wasm",
             "face_landmarker.task", "LICENSE"})
        for nome, sha in esperados.items():
            with self.subTest(arquivo=nome):
                self.assertEqual(hashlib.sha256((MEDIAPIPE / nome).read_bytes()).hexdigest(), sha)
        self.assertIn("Apache License", (MEDIAPIPE / "LICENSE").read_text(encoding="utf-8"))
        # a 1.x manda métricas ao Google: a vendorizada não pode ter esse endereço
        self.assertNotIn(b"odml.pa.googleapis.com", (MEDIAPIPE / "vision_bundle.mjs").read_bytes())

    def test_nucleo_no_bundle_proprio_e_mediapipe_fora_dos_bundles(self):
        assets = _assets()
        self.assertIn(("include", "gz_clinica.camera_guiada"), assets["web.assets_backend"])
        nucleo = assets["gz_clinica.camera_guiada"]
        self.assertIn("gz_clinica/static/src/js/camera_guiada/camera_guiada.js", nucleo)
        self.assertIn("gz_clinica/static/src/css/camera_guiada.css", nucleo)
        IrAsset = self.env["ir.asset"]
        for bundle in ("web.assets_backend", "web.assets_frontend", "gz_clinica.camera_guiada"):
            caminhos = [p[0] for p in IrAsset._get_asset_paths(bundle, {})]
            with self.subTest(bundle=bundle):
                self.assertFalse([p for p in caminhos if "/static/lib/mediapipe/" in p])
        caminhos = [p[0] for p in IrAsset._get_asset_paths("web.assets_backend", {})]
        self.assertTrue(any(p.endswith("/camera_guiada/camera_guiada.js") for p in caminhos))
        # o `captura_util.js` da FJ2 ficou só como fachada: nada de lógica, só o núcleo
        fachada = (MODULO / "static" / "src" / "js" / "captura_foto" / "captura_util.js").read_text(
            encoding="utf-8")
        self.assertEqual(set(re.findall(r'from "([^"]+)"', fachada)),
                         {"../camera_guiada/camera", "../camera_guiada/analise"})
        self.assertNotIn("getContext", fachada)
        self.assertNotIn("for (", fachada)

    def test_nucleo_nao_depende_do_odoo(self):
        pasta = MODULO / "static" / "src" / "js" / "camera_guiada"
        self.assertEqual(sorted(p.name for p in pasta.glob("*.js")),
                         ["analise.js", "camera.js", "camera_guiada.js", "rosto.js"])
        for arquivo in pasta.glob("*.js"):
            # sem os comentários (o topo de camera_guiada.js mostra como importar)
            texto = re.sub(r"/\*.*?\*/", "", arquivo.read_text(encoding="utf-8"), flags=re.S)
            texto = re.sub(r"^\s*//.*$", "", texto, flags=re.M)
            with self.subTest(arquivo=arquivo.name):
                importados = re.findall(r'from "([^"]+)"', texto)
                self.assertTrue(importados or arquivo.name == "analise.js")
                self.assertTrue(all(i.startswith("./") for i in importados), importados)
                # nenhum endereço de fora (só o namespace do SVG, que não é pedido de rede)
                enderecos = set(re.findall(r"https?://[\w.-]+\.[a-z]{2,}[^\s\"'`]*", texto))
                self.assertEqual(enderecos - {"http://www.w3.org/2000/svg"}, set())


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fk1")
class TestFk1CameraGuiadaHoot(HttpCase):

    def test_hash_do_filtro(self):
        # Os valores de referência de web/tests/test_js.py::test_generate_hoot_hash.
        self.assertEqual(_hoot_hash("@web/core"), "e39ce9ba")

    @odoo.tests.no_retry
    def test_hoot_camera_guiada_e_acao(self):
        # Sem os testes no bundle, o filtro não acha a suíte e o Hoot roda TODOS os testes do
        # Odoo: falha logo, com o motivo.
        assets = _assets()
        self.assertIn(TESTES_HOOT, assets.get("web.assets_unit_tests", []))
        self.assertIn("gz_clinica/static/tests/helpers/*.js", assets["web.assets_unit_tests"])
        for nome in ("camera_guiada.test.js", "captura_foto.test.js"):
            self.assertTrue((MODULO / "static" / "tests" / nome).exists(), nome)
        filtro = _hoot_hash("@gz_clinica")
        self.browser_js(
            f"/web/tests?headless&loglevel=2&preset=desktop&timeout=20000&id={filtro}",
            "", "", login="admin", timeout=900,
            success_signal="[HOOT] Test suite succeeded",
            error_checker=_hoot_erro,
        )


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fk1")
class TestFk1CameraGuiadaTour(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env["res.partner"]
        cls.rosto = Partner.create({"name": PACIENTE_ROSTO, "is_paciente": True})
        cls.documento = Partner.create({"name": PACIENTE_DOCUMENTO, "is_paciente": True})

    def _imagem(self, parceiro):
        parceiro.invalidate_recordset(["image_1920"])
        self.assertTrue(parceiro.image_1920, f"nada gravado em {parceiro.name}")
        return Image.open(io.BytesIO(base64.b64decode(parceiro.image_1920)))

    @odoo.tests.no_retry
    def test_tour_camera_guiada(self):
        self.assertIn("gz_clinica/static/tests/tours/*.js", _assets().get("web.assets_tests", []))
        self.start_tour("/odoo", "gz_clinica_camera_guiada", login="admin", timeout=300)
        # rosto: o quadrado de 1080 px
        rosto = self._imagem(self.rosto)
        self.assertEqual(rosto.size, (1080, 1080))
        # documento: o recorte da moldura (formato ID-1), 1600 px de largura, sem espelho
        doc = self._imagem(self.documento)
        largura, altura = doc.size
        self.assertEqual(largura, 1600)
        self.assertAlmostEqual(largura / altura, 85.6 / 54, delta=0.03)
        rgb = doc.convert("RGB")
        esquerda = rgb.getpixel((int(largura * 0.15), int(altura * 0.4)))
        direita = rgb.getpixel((int(largura * 0.85), int(altura * 0.4)))
        self.assertGreater(esquerda[0], 150, esquerda)   # vermelho à esquerda
        self.assertGreater(direita[2], 150, direita)     # azul à direita
