# -*- coding: utf-8 -*-
"""Correção 2 da obra 0512 (reauditoria 0512a), adesão.

* RA-6: encerrar o pedido JÁ aprovado recusa apontando o "Tirar do contrato" da ficha (com o termo
  do titular, ARQ-Q57), e não mais "desligue o vínculo" — o "Ativo" é só leitura e a gravação
  direta é a saída por fora (Q63). Vermelho no 908dc1d: a frase mandava desligar o vínculo.

Rodar: --test-tags gz_0512_corr2
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, contato_de_teste

from .test_adesao import ENVIO, TestAprovacaoHumana, _Base


@tagged("post_install", "-at_install", "gz_0512_corr2")
class TestPedidoAprovadoApontaTirarDoContrato(GzClinicaTestCase, _Base):

    # o cenário do pedido enviado é o da aprovação humana (sem herdar os testes dela)
    _enviada = TestAprovacaoHumana._enviada

    def setUp(self):
        super().setUp()
        self.titular, self.vinculo = self._cenario(self.env, dependentes_max=2)
        contato_de_teste(self.titular, phone="+55 48 96666-1212")
        trava = patch(ENVIO, return_value={"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)

    def test_ra6_encerrar_o_aprovado_aponta_tirar_do_contrato(self):
        adesao = self._enviada(["Lia Souza Lima"])
        adesao.action_aprovar()
        self.assertEqual(adesao.estado, "concluida")
        with self.assertRaises(UserError) as erro:
            adesao._gz_encerrar("desistiu", momento="cancelado", avisar=False)
        texto = erro.exception.args[0]
        self.assertIn("Tirar do contrato", texto)
        self.assertNotIn("desligue o vínculo", texto)
        self.assertTrue(adesao.vinculo_ids.ativo, "nada saiu")
