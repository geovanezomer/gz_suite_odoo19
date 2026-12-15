# -*- coding: utf-8 -*-
"""Os testes Hoot da captura de foto do `gz_clinica` (2010c, FJ2:
`gz_clinica/static/tests/captura_foto.test.js`) — o quadro mais nítido, a gravação sem espelho, a
câmera lembrada e a `ImageCapture.takePhoto()` — no Chrome sem tela, pelo `/web/tests` do Odoo 19
(o mesmo mecanismo de `web/tests/test_js.py`, filtrado na suíte `@gz_clinica`).

Moram aqui porque a lista desta tarefa não inclui `gz_clinica/tests`; o `gz_clinica_adesao` depende
do `gz_clinica` e o bundle de testes leva os dois."""
import ast
import pathlib

import odoo.tests

#: o arquivo de testes e o bundle onde ele precisa estar (manifesto do gz_clinica)
TESTES = "gz_clinica/static/tests/*.test.js"
MANIFESTO = pathlib.Path(__file__).parents[2] / "gz_clinica" / "__manifest__.py"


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


@odoo.tests.tagged("post_install", "-at_install", "gz_adesao", "gz_up_fj2")
class TestFj2CapturaHoot(odoo.tests.HttpCase):

    def test_hash_do_filtro(self):
        # Os valores de referência de web/tests/test_js.py::test_generate_hoot_hash.
        self.assertEqual(_hoot_hash("@web/core"), "e39ce9ba")

    @odoo.tests.no_retry
    def test_hoot_captura_foto(self):
        # Sem os testes no bundle, o filtro não acha a suíte e o Hoot roda TODOS os testes do
        # Odoo: falha logo, com o motivo.
        assets = ast.literal_eval(MANIFESTO.read_text(encoding="utf-8"))["assets"]
        self.assertIn(TESTES, assets.get("web.assets_unit_tests", []),
                      "os testes Hoot da captura não estão no bundle de testes do gz_clinica")
        filtro = _hoot_hash("@gz_clinica")
        self.browser_js(
            f"/web/tests?headless&loglevel=2&preset=desktop&timeout=15000&id={filtro}",
            "", "", login="admin", timeout=600,
            success_signal="[HOOT] Test suite succeeded",
            error_checker=_hoot_erro,
        )
