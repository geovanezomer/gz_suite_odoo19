# -*- coding: utf-8 -*-
"""Runs the module's hoot suite (static/tests/*.test.js) in headless Chrome.

Same mechanism as ``web/tests/test_js.py`` (``/web/tests`` + HOOT job id
filter), restricted to the ``@gz_conciliacao`` suites.
"""
import logging
from pathlib import Path

import odoo.tests

_logger = logging.getLogger(__name__)

STATIC = Path(__file__).resolve().parent.parent / 'static'


def _hoot_hash(texto):
    """Same hash as HOOTCommon._generate_hash (web/tests/test_js.py)."""
    valor = 0
    for char in texto:
        valor = (valor << 5) - valor + ord(char)
        valor &= 0xFFFFFFFF
    return f'{valor:08x}'


def _hoot_error_checker(message):
    # Same rule as web.tests.test_js.unit_test_error_checker.
    return '[HOOT]' not in message


@odoo.tests.tagged('post_install', '-at_install', 'gzc_ui')
class TestHoot(odoo.tests.HttpCase):

    def test_hash_do_filtro(self):
        # Reference values from web/tests/test_js.py::test_generate_hoot_hash.
        self.assertEqual(_hoot_hash('@web/core'), 'e39ce9ba')
        self.assertEqual(_hoot_hash('@web/core/autocomplete'), '69a6561d')

    @odoo.tests.no_retry
    def test_hoot_conciliar(self):
        filtro = _hoot_hash('@gz_conciliacao')
        self.browser_js(
            f'/web/tests?headless&loglevel=2&preset=desktop&timeout=15000&id={filtro}',
            '', '', login='admin', timeout=900,
            success_signal='[HOOT] Test suite succeeded',
            error_checker=_hoot_error_checker,
        )

    def test_sem_dom_direto(self):
        """U17: no document.querySelector(All) in the workspace sources."""
        ofensores = [
            str(p.relative_to(STATIC))
            for p in (STATIC / 'src').rglob('*.js')
            if 'document.querySelector' in p.read_text(encoding='utf-8')
        ]
        self.assertFalse(ofensores, 'document.querySelector found in: %s' % ofensores)

    def test_sem_teclas_proibidas(self):
        """`?` and `/` are not hotkeys in Odoo 19 (AUTHORIZED_KEYS)."""
        fonte = (STATIC / 'src' / 'conciliar' / 'conciliar_action.js').read_text(encoding='utf-8')
        self.assertNotIn('add("?"', fonte)
        self.assertNotIn('add("/"', fonte)
        self.assertIn('useHotkey(tecla, cb, { area, ...opcoes })', fonte)
