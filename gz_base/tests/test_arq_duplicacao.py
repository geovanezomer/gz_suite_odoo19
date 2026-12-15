# -*- coding: utf-8 -*-
"""ARQ-7 (15/12/2026): o verificador de DUPLICAÇÃO do `gz_base/lint.py` e a sua linha de base.

Cada detector tem o seu "morde" numa suíte plantada em pasta temporária; a catraca de verdade
(`test_suite_sem_duplicacao_nova`) compara a suíte com `gz_base/duplicacao_base.txt`.

Falha na 19.0.2.6.0: `lint.duplicacoes` e a linha de base não existiam.
"""
import os
import pathlib
import tempfile

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

_COPIA = (
    "def {nome}({arg}):\n"
    '    """{doc}"""\n'
    "    {v} = ({arg} or '').strip()\n"
    "    if not {v}:\n"
    "        return ''\n"
    "    {v} = {v}.replace('.', '').replace('-', '')\n"
    "    if {v}.isdigit():\n"
    "        {v} = {v}.lstrip('0')\n"
    "    return {v} or '0'\n")


def _suite(pasta, modulos):
    """modulos = {"gz_a": {"models/m.py": texto}}; cria o manifesto de cada um."""
    for modulo, arquivos in modulos.items():
        arquivos = dict(arquivos, **{"__manifest__.py": "{'name': 'x', 'version': '19.0.1.0.0'}\n"})
        for relativo, texto in arquivos.items():
            caminho = os.path.join(pasta, modulo, relativo)
            os.makedirs(os.path.dirname(caminho), exist_ok=True)
            with open(caminho, "w", encoding="utf-8") as arquivo:
                arquivo.write(texto)


def _raiz():
    return str(pathlib.Path(get_module_path("gz_base")).parent)


@tagged("post_install", "-at_install", "gz_base", "gz_arq_dup")
class TestDuplicacao(TransactionCase):

    def _grupos(self, pasta, tipo=None):
        from odoo.addons.gz_base import lint
        return [g for g in lint.duplicacoes(pasta) if tipo in (None, g["tipo"])]

    def test_funcoes_copiadas_com_outros_nomes(self):
        with tempfile.TemporaryDirectory() as pasta:
            _suite(pasta, {
                "gz_a": {"models/a.py": _COPIA.format(nome="normaliza", arg="raw", v="t", doc="Um.")},
                "gz_b": {
                    "models/b.py": _COPIA.format(nome="outro_nome", arg="valor", v="x", doc="Dois."),
                    "models/curta.py": "def f(a):\n    return a\n",
                    # override com super() e testes ficam de fora
                    "models/s.py": "class M:\n    def w(self, a):\n        super().w(a)\n" + "        a = 1\n" * 9,
                    "tests/t.py": _COPIA.format(nome="normaliza", arg="raw", v="t", doc="x")},
            })
            grupos = self._grupos(pasta, "funcao")
            self.assertEqual(len(grupos), 1, grupos)
            self.assertIn("idênticas", grupos[0]["rotulo"])
            self.assertEqual([m[0] for m in grupos[0]["membros"]],
                             ["gz_a/models/a.py:normaliza", "gz_b/models/b.py:outro_nome"])

    def test_mesmo_metodo_no_mesmo_modelo_nao_e_duplicacao(self):
        corpo = "    def calcula(self, a):\n" + "".join("        a = a + %d\n" % i for i in range(1, 9))
        with tempfile.TemporaryDirectory() as pasta:
            _suite(pasta, {
                "gz_a": {"models/a.py": "class A:\n    _inherit = 'res.partner'\n" + corpo},
                "gz_b": {"models/b.py": "class B:\n    _inherit = 'res.partner'\n" + corpo}})
            self.assertEqual(self._grupos(pasta, "funcao"), [])

    def test_textos_de_tela_repetidos(self):
        msg = "Esta mensagem aparece em dois lugares de propósito."
        with tempfile.TemporaryDirectory() as pasta:
            _suite(pasta, {
                "gz_a": {"models/a.py": "def f(self):\n    return _('%s')\n" % msg},
                "gz_b": {"views/v.xml": '<odoo><template><p>%s</p></template></odoo>' % msg,
                         "models/curto.py": "x = _('Texto curto')\ny = _('Texto curto')\n",
                         "views/d.xml": "<odoo><field name='domain'>[('name', '=', '%s')]</field></odoo>" % msg}})
            grupos = self._grupos(pasta, "texto")
            self.assertEqual(len(grupos), 1, grupos)
            self.assertEqual(len(grupos[0]["membros"]), 2)

    def test_constantes_e_selecoes_copiadas(self):
        with tempfile.TemporaryDirectory() as pasta:
            _suite(pasta, {
                "gz_a": {"models/a.py": (
                    "DIAS = 7\nTIMEOUT = 15\nTEXTO = 'Somente o gestor pode transferir o paciente.'\n"
                    "MOTIVO = [('a', 'A'), ('b', 'B'), ('c', 'C')]\n"
                    "_ORDEM = ('a', 'b', 'c')\n"
                    "def f():\n    dom = [('x', '=', 1), ('y', '=', 2), ('z', '=', 3)]\n")},
                "gz_b": {"models/b.py": (
                    "DIAS = 7\nTIMEOUT = 60\nTEXTO = 'Apenas o gestor pode transferir o paciente.'\n"
                    "MOTIVO = [('a', 'Um'), ('b', 'Dois'), ('c', 'Tres')]\n"
                    "def g():\n    dom = [('x', '=', 1), ('y', '=', 2), ('z', '=', 3)]\n")}})
            rotulos = sorted(g["rotulo"] for g in self._grupos(pasta, "constante"))
            self.assertEqual(len(rotulos), 3, rotulos)
            self.assertTrue(any("TEXTO — VALORES DIFERENTES" in r for r in rotulos), rotulos)
            self.assertTrue(any(r.startswith("DIAS") for r in rotulos), rotulos)
            self.assertFalse(any(r.startswith("TIMEOUT") for r in rotulos), rotulos)
            colecoes = self._grupos(pasta, "colecao")
            self.assertEqual(len(colecoes), 1, colecoes)
            self.assertTrue(colecoes[0]["rotulo"].startswith("seleção"), colecoes)

    def test_linha_de_base_so_acusa_o_novo(self):
        from odoo.addons.gz_base import lint
        with tempfile.TemporaryDirectory() as pasta:
            base = os.path.join(pasta, "base.txt")
            _suite(pasta, {
                "gz_a": {"models/a.py": "DIAS = 7\n"}, "gz_b": {"models/b.py": "DIAS = 7\n"}})
            lint.gravar_linha_de_base(pasta, base)
            self.assertEqual(lint.duplicacoes_novas(lint.duplicacoes(pasta), lint.ler_linha_de_base(base)), [])
            self.assertEqual(lint._main([pasta, "--linha-de-base", base]), 0)
            # terceira cópia da dívida velha: reprova
            _suite(pasta, {"gz_c": {"models/c.py": "DIAS = 7\n"}})
            self.assertEqual(lint._main([pasta, "--linha-de-base", base]), 1)
            # regravar a base aceita a dívida
            lint.gravar_linha_de_base(pasta, base)
            self.assertEqual(lint._main([pasta, "--linha-de-base", base]), 0)
            # função nova copiada: reprova
            _suite(pasta, {"gz_a": {"models/f.py": _COPIA.format(nome="a", arg="r", v="t", doc="x")},
                           "gz_b": {"models/f.py": _COPIA.format(nome="b", arg="s", v="u", doc="")}})
            self.assertEqual(lint._main([pasta, "--linha-de-base", base]), 1)

    def test_suite_sem_duplicacao_nova(self):
        """A catraca: a suíte de verdade × `gz_base/duplicacao_base.txt`. Falhou? Chame o dono da regra
        em vez de copiar; se a dívida baixou, regrave a base (`lint.py . --gravar-linha-de-base`)."""
        from odoo.addons.gz_base import lint
        novos = lint.duplicacoes_novas(lint.duplicacoes(_raiz()), lint.ler_linha_de_base())
        self.assertFalse(novos, "duplicação nova:\n" + "\n".join(
            "%s %s: %s" % (g["tipo"], g["rotulo"], "; ".join(m[1] for m in g["membros"])) for g in novos))
