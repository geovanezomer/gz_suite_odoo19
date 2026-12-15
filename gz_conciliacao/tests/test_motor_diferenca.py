# -*- coding: utf-8 -*-
"""Difference: materiality, account by direction/sign, tolerance (V7-a), partial split (§3.6)."""
from odoo.tests import BaseCase, tagged

from odoo.addons.gz_conciliacao.motor import diferenca as dif

from .test_motor_camadas import cfg


@tagged('post_install', '-at_install', 'gzc', 'gzc_motor')
class TestMotorDiferenca(BaseCase):

    def test_sem_diferenca(self):
        self.assertIsNone(dif.calcular(-10000, [-10000], cfg()))
        self.assertIsNone(dif.calcular(50000, [30000, 20000], cfg()))

    def test_materialidade_inteira(self):
        c = cfg(dif_abs=100, dif_pct_bp=50)          # min(R$ 1,00; 0,5 %)
        self.assertTrue(dif.imaterial(50, 10000, c))  # 0,50 of 100,00 = 0,5 %
        self.assertFalse(dif.imaterial(51, 10000, c))
        self.assertTrue(dif.imaterial(100, 100000, c))
        self.assertFalse(dif.imaterial(101, 100000, c))

    def test_natureza_por_sentido_e_sinal(self):
        c = cfg()
        casos = [
            (100080, [100000], "juros_recebidos"),     # in, received more
            (99950, [100000], "desconto_concedido"),   # in, received less
            (-50060, [-50000], "juros_pagos"),         # out, paid more
            (-99950, [-100000], "desconto_obtido"),    # out, paid less
            (10005, [10000], "arredondamento"),        # < 0,10
        ]
        for valor, residuais, natureza in casos:
            with self.subTest(valor=valor):
                d = dif.calcular(valor, residuais, c)
                self.assertEqual((d.modo, d.natureza, d.material), ("baixar", natureza, False))
                self.assertEqual(d.account_id, c.conta_diferenca(natureza))
                self.assertEqual(d.valor, abs(valor) - sum(abs(r) for r in residuais))

    def test_tarifa_so_por_escolha(self):
        c = cfg()
        self.assertEqual(dif.calcular(99950, [100000], c).natureza, "desconto_concedido")
        self.assertEqual(dif.calcular(99950, [100000], c, preferir_tarifa=True).natureza, "tarifa")

    def test_material_parcial_e_adiantamento(self):
        d = dif.calcular(-40000, [-100000], cfg())
        self.assertEqual((d.modo, d.material, d.account_id, d.valor), ("parcial", True, None, -60000))
        d = dif.calcular(11000, [10000], cfg())
        self.assertEqual((d.modo, d.material), ("adiantamento", True))

    def test_imaterial_sem_conta_vira_parcial(self):
        d = dif.calcular(-10000, [-10013], cfg(contas_diferenca={}))
        self.assertEqual((d.modo, d.material, d.account_id), ("parcial", False, None))

    def test_tolerancia_v7a(self):
        c = cfg(tol_valor=5)
        d = dif.calcular(-100003, [-100000], c)
        self.assertEqual((d.modo, d.natureza, d.account_id), ("baixar", "arredondamento", 5199))
        self.assertTrue(dif.conta_como_exata(d, c))
        sem = cfg(tol_valor=5, contas_diferenca={"juros_pagos": 5102})
        d = dif.calcular(-100003, [-100000], sem)
        self.assertIsNone(d.account_id)
        self.assertFalse(dif.conta_como_exata(d, sem))
        # outside the tolerance: an ordinary (blue) write-off, even to the rounding account
        d = dif.calcular(-100008, [-100000], c)
        self.assertEqual(d.natureza, "arredondamento")
        self.assertFalse(dif.conta_como_exata(d, c))
        self.assertTrue(dif.conta_como_exata(None, c))
        self.assertFalse(dif.conta_como_exata(dif.calcular(-10005, [-10000], cfg()), cfg()))

    def test_alocar_parcial_por_vencimento(self):
        self.assertEqual(dif.alocar_parcial(-35000, [(1, 100000)]), ((1, 35000),))
        self.assertEqual(dif.alocar_parcial(500, [(1, 300), (2, 300), (3, 300)]), ((1, 300), (2, 200)))
        self.assertEqual(dif.alocar_parcial(1000, [(1, 300), (2, 300)]), ((1, 300), (2, 700)),
                         "the last item receives what is left")
