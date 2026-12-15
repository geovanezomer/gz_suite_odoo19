# -*- coding: utf-8 -*-
"""Obra ARQ, F2 (15/12/2026): a FÁBRICA do pedido de adesão (`tests/fabrica.py`). A regra que fez
remendar dezenas de testes — o "Aprovar" exige o termo assinado (Q59) — é cumprida pela fábrica.
Vermelho na 19.0.5.50.1: `gz_clinica_adesao.tests.fabrica` não existia.

Rodar: --test-tags gz_f2_fabrica
"""
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests import fabrica as fabrica_familia
from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from . import fabrica


@tagged("post_install", "-at_install", "gz_f2_fabrica", "gz_clinica_adesao")
class TestFabricaDoPedido(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.unidade = cls.env["res.company"].create({"name": "Unidade F2 (adesão)"})
        cls.unidade.partner_id.tz = "America/Sao_Paulo"
        convenio = fabrica_familia.convenio(cls.env, "Cooperativa F2 (adesão)",
                                            convenio_company_id=cls.unidade.id)
        fabrica_familia.plano(cls.env, convenio, dependentes_max=5, trocas_max=5)
        titular = fabrica_familia.pessoa(cls.env, "Marina F2 Lima",
                                         vat=fabrica_familia.cpf("713370001"),
                                         phone="+55 48 99977-0001")
        cls.vinculo = fabrica_familia.titular(cls.env, convenio, titular)

    def _pessoas(self, *nomes):
        return [fabrica.pessoa_do_pedido(nome, fabrica_familia.cpf("7133799%02d" % n))
                for n, nome in enumerate(nomes, 1)]

    def test_pedido_na_conferencia_ja_tem_o_termo_assinado(self):
        pedido = fabrica.pedido(self.vinculo, self.unidade, self._pessoas("Lia F2 Dias"))
        self.assertEqual(pedido.estado, "pendente")
        self.assertEqual(pedido.contrato_id.estado, "assinado")
        self.assertEqual(pedido.contrato_id.dependente_vinculo_ids, pedido.vinculo_ids)
        self.assertFalse(pedido.vinculo_ids.ativo, "aguardando aprovação")

    def test_pedido_aprovado_pelo_caminho_de_verdade(self):
        pedido = fabrica.pedido_aprovado(self.vinculo, self.unidade,
                                         self._pessoas("Davi F2 Dias", "Eva F2 Dias"))
        self.assertEqual(pedido.estado, "concluida")
        self.assertTrue(all(pedido.vinculo_ids.mapped("ativo")))

    def test_sem_termo_a_aprovacao_recusa(self):
        """A regra Q59 vale para o pedido da fábrica (a fábrica não a contorna)."""
        pedido = fabrica.pedido(self.vinculo, self.unidade, self._pessoas("Gil F2 Dias"),
                                termo=None)
        with self.assertRaisesRegex(UserError, "não tem termo assinado"):
            pedido.action_aprovar()
        fabrica.simular_termo_assinado(pedido)
        pedido.action_aprovar()
        self.assertEqual(pedido.estado, "concluida")
