# -*- coding: utf-8 -*-
"""ARQ-7 (pacote B, 12/11/2026): marca de despacho no catálogo de pontos.

Há ponto em que o erro TEM de subir (envio, assinatura, cobrança): isolar com `_gz_contribuir`
engoliria a falha e o envio apareceria como feito. A marca `@gz_despacho` diz isso no próprio
método — o catálogo conta o ponto como tratado e mostra o tipo —, em vez de uma lista à mão.

Falha na 19.0.2.5.0: `gz_despacho` não existia e o catálogo dava "SEM ISOLAMENTO".
"""
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


def _classes():
    """As classes do cenário (montadas na hora: o import falhar é o vermelho, não o carregamento
    da suíte inteira)."""
    from odoo.addons.gz_base.models.gz_extensao import gz_despacho

    class _Base:
        def _gz_enviar(self, canal):
            """Envia pelo canal; quem trata o canal responde."""
            raise ValueError("canal desconhecido: %s" % canal)

    class _Implementador(_Base):
        @gz_despacho
        def _gz_enviar(self, canal):
            if canal == "x":
                return True
            return super()._gz_enviar(canal)

    class _SemMarca(_Base):
        def _gz_enviar(self, canal):
            return super()._gz_enviar(canal)

    # o catálogo identifica o módulo pelo __module__ da função ("odoo.addons.<módulo>...")
    _Base._gz_enviar.__module__ = "odoo.addons.gz_declara.models.x"
    _Implementador._gz_enviar.__module__ = "odoo.addons.gz_trata.models.y"
    _SemMarca._gz_enviar.__module__ = "odoo.addons.gz_trata.models.y"
    return _Implementador, _SemMarca


@tagged("post_install", "-at_install", "gz_base", "gz_b3", "gz_extensao")
class TestMarcaDeDespacho(TransactionCase):

    def test_marca(self):
        _Implementador, _SemMarca = _classes()
        self.assertTrue(_Implementador._gz_enviar._gz_despacho)
        self.assertFalse(getattr(_SemMarca._gz_enviar, "_gz_despacho", False))
        # a marca não muda o comportamento: o erro do caso não tratado sobe
        with self.assertRaises(ValueError):
            _Implementador()._gz_enviar("y")

    def test_catalogo_conta_despacho_como_tratado(self):
        _Implementador, _SemMarca = _classes()
        Registro = self.env["gz.extensao.registro"]
        marcado = Registro._gz_analisar(_Implementador(), "_gz_enviar")
        self.assertEqual(marcado["implementadores"], ["gz_declara", "gz_trata"])
        self.assertTrue(marcado["isolado"])
        self.assertEqual(marcado["tipo"], "despacho")
        sem = Registro._gz_analisar(_SemMarca(), "_gz_enviar")
        self.assertFalse(sem["isolado"])
        self.assertEqual(sem["tipo"], "contribuicao")

    def test_relatorio_mostra_o_tipo(self):
        _Implementador, _SemMarca = _classes()
        Registro = self.env["gz.extensao.registro"]
        ponto = dict(Registro._gz_analisar(_Implementador(), "_gz_enviar"),
                     modelo="x.y", metodo="_gz_enviar")
        with patch.object(type(Registro), "gz_pontos", lambda self: [ponto]):
            texto = Registro.gz_relatorio()
        self.assertIn("x.y._gz_enviar  [despacho]", texto)

    def test_guarda_de_isolamento_vira_catraca(self):
        """O ponto já medido sem isolamento passa; o ponto NOVO sem isolamento reprova."""
        from .catraca_b3 import PONTOS_SEM_ISOLAMENTO
        from .test_gz_extensao_registro import TestRegistroPontos
        Registro = self.env["gz.extensao.registro"]
        caso = TestRegistroPontos("test_todo_ponto_esta_isolado")
        caso.Registro = Registro
        modelo, metodo = sorted(PONTOS_SEM_ISOLAMENTO)[0]
        antigo = {"modelo": modelo, "metodo": metodo, "implementadores": ["a", "b"], "isolado": False}
        novo = dict(antigo, modelo="x.y", metodo="_gz_ponto_novo")
        with patch.object(type(Registro), "gz_sem_isolamento", lambda self: [antigo]):
            caso.test_todo_ponto_esta_isolado()
        with patch.object(type(Registro), "gz_sem_isolamento", lambda self: [antigo, novo]):
            with self.assertRaises(AssertionError):
                caso.test_todo_ponto_esta_isolado()
