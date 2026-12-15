# -*- coding: utf-8 -*-
"""Static guard: the pure packages (motor/, importacao/) never import Odoo."""
import ast
import os
import re

from odoo.tests import BaseCase, tagged

RAIZ_MODULO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACOTES_PUROS = ("motor", "importacao")
_RE_IMPORT_DINAMICO = re.compile(r"""(import_module|__import__)\(\s*['"]odoo""")


def violacoes_pureza(caminho):
    """Lines of ``caminho`` that would pull Odoo into a pure package."""
    with open(caminho, encoding="utf-8") as arquivo:
        fonte = arquivo.read()
    achados = []
    for no in ast.walk(ast.parse(fonte, filename=caminho)):
        if isinstance(no, ast.Import):
            for nome in no.names:
                if nome.name == "odoo" or nome.name.startswith("odoo."):
                    achados.append((no.lineno, "import %s" % nome.name))
        elif isinstance(no, ast.ImportFrom):
            modulo = no.module or ""
            if no.level == 0 and (modulo == "odoo" or modulo.startswith("odoo.")):
                achados.append((no.lineno, "from %s import" % modulo))
            elif no.level >= 2:
                # "from ..models import x" leaves the pure package and
                # reaches ORM code of the addon.
                achados.append((no.lineno, "from %s%s import (outside the pure package)" % (
                    "." * no.level, modulo)))
    for numero, linha in enumerate(fonte.splitlines(), start=1):
        if _RE_IMPORT_DINAMICO.search(linha):
            achados.append((numero, linha.strip()))
    return achados


def arquivos_puros():
    for pacote in PACOTES_PUROS:
        base = os.path.join(RAIZ_MODULO, pacote)
        if not os.path.isdir(base):
            continue
        for pasta, _subpastas, nomes in os.walk(base):
            for nome in sorted(nomes):
                if nome.endswith(".py"):
                    yield os.path.join(pasta, nome)


@tagged('post_install', '-at_install', 'gzc', 'gzc_motor')
class TestMotorPuro(BaseCase):

    def test_pacotes_puros_sem_odoo(self):
        arquivos = list(arquivos_puros())
        self.assertTrue(any(os.sep + "motor" + os.sep in a for a in arquivos),
                        "motor/ not found: the guard would pass vacuously")
        erros = []
        for caminho in arquivos:
            for numero, trecho in violacoes_pureza(caminho):
                erros.append("%s:%d: %s" % (os.path.relpath(caminho, RAIZ_MODULO), numero, trecho))
        self.assertFalse(erros, "Pure packages must not import Odoo:\n" + "\n".join(erros))

    def test_detector_pega_as_formas_proibidas(self):
        """The detector itself fails on every forbidden form (guards the guard)."""
        import tempfile
        casos = {
            "import odoo\n": 1,
            "import odoo.tools as tools\n": 1,
            "from odoo import fields\n": 1,
            "from odoo.tools import float_round\n": 1,
            "from ..models import x\n": 1,
            "import importlib\nm = importlib.import_module('odoo.fields')\n": 1,
            "from . import tipos\nimport re\n# import odoo (comment)\n": 0,
            "from .normalizar import tokens\n": 0,
        }
        for fonte, esperado in casos.items():
            with self.subTest(fonte=fonte):
                with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tmp:
                    tmp.write(fonte)
                try:
                    self.assertEqual(len(violacoes_pureza(tmp.name)), esperado)
                finally:
                    os.unlink(tmp.name)
