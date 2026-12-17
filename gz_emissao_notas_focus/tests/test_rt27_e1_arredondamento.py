# -*- coding: utf-8 -*-
"""RT27 E1 — vermelho: o ``gz_calcular`` arredonda meio para cima (ENG-03/FISC-14).

Contra 19.0.18.12.0 falha: o ``round()`` de float dava 4,00 para 20.025,00 × 0,02% (o float
guarda 4,00499…) e 10,88 para 54.425,00 × 0,02%. Não importa ``reforma_calculo``, de propósito:
roda igual na base antiga para provar o defeito.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e1")
class TestRt27Arredondamento(TransactionCase):

    def test_gz_calcular_meio_para_cima(self):
        """ENG-03/FISC-14: o `round` de float do gz_calcular dava 4,00 e 10,88."""
        self.env["gz.aliquota.ibscbs"].create({
            "nome": "RT27 teste 0,02%", "data_inicio": "2031-01-01", "data_fim": "2031-12-31",
            "ibs_uf": 0.02, "ibs_mun": 0.02, "cbs": 0.02})
        integral = self.env["gz.classificacao.tributaria"].search([("codigo", "=", "000001")],
                                                                  limit=1)
        r = integral.gz_calcular(20025.00, data="2031-06-15")
        self.assertEqual(r["ibs_uf_valor"], "4.01")
        self.assertEqual(r["cbs_valor"], "4.01")
        self.assertEqual(r["ibs_valor_total"], "8.02")
        r = integral.gz_calcular(54425.00, data="2031-06-15")
        self.assertEqual(r["ibs_mun_valor"], "10.89")
        self.assertEqual(r["ibs_cbs_base_calculo"], 54425.0)
