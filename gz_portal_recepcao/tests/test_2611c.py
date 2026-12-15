# -*- coding: utf-8 -*-
"""2611c (dono, 02/11/2026): na inclusão de dependente, a conferência É dos dependentes.

* o bloco dos dependentes da ficha vem em destaque, com o aviso "Confira com atenção o nome, a
  idade e o CPF de cada dependente" (e é ele que o item do checklist realça ao clicar);
* o item do checklist diz o que conferir (nome, idade e CPF); a frase de cima não fala de foto.

Vermelhos contra `entrega-2611b`: sem o aviso nem o destaque; o item falava em "erro de
digitação"; a frase de cima falava de foto na inclusão."""
from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao


@tagged("post_install", "-at_install", "gz_up_2611c", "gz_portal_recepcao")
class Test2611cDependentesEmDestaque(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()

    def setUp(self):
        super().setUp()
        self.d1 = self.dados[self.u1.id]
        self._entrar(self.recep[self.u1.id])

    def _html(self, chave):
        return self.url_open(AREA + "/pedido/%d" % self.d1[chave].id).text

    def test_inclusao_destaca_os_dependentes(self):
        html = self._html("conferir")
        self.assertIn('class="gz-deps-conferir gz-hl"', html)
        self.assertIn('data-gz-hl="deps"', html, "o item do checklist realça o bloco")
        self.assertIn("Confira com atenção o nome, a idade e o CPF de cada dependente", html)
        self.assertIn("Conferi com atenção o nome, a idade e o CPF de cada dependente", html)
        self.assertNotIn("a foto e o dado a comparar", html)
        self.assertIn("Confira os dependentes em destaque", html)

    def test_cadastro_continua_como_era(self):
        html = self._html("conferir_cadastro")
        self.assertNotIn("gz-deps-conferir", html)
        self.assertNotIn("Confira com atenção o nome, a idade e o CPF", html)
        self.assertIn("a foto e o dado a comparar", html)
