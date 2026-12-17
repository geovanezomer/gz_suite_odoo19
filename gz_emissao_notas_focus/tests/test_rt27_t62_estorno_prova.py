# -*- coding: utf-8 -*-
"""RT27 E10 — T62, a prova do defeito (BUG-02): o estorno RECALCULA a CBS e perde o centavo
acertado na fatura.

Só usa o que existe no grupo A (impostos de CBS/IBS montados à mão, sem o botão), para rodar
também contra 5ed8682: lá a nota de crédito sai com CBS 1.563,21 (o motor em `round_globally`)
para uma fatura de 1.563,20, e o cliente fica com 0,01 em aberto. No ramo, o estorno espelha a
origem (`_gz_rt_espelhar_estorno`).
"""
from datetime import date

from odoo.tests import freeze_time, tagged

from .rt27_comum import Rt27Comum


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e10")
class TestRt27EstornoProva(Rt27Comum):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa.tax_calculation_rounding_method = "round_globally"
        Conta = cls.env["account.account"]
        conta = Conta.create({"name": "CBS a recolher (prova)", "code": "201010917",
                              "account_type": "liability_current"})
        cls.reforma = cls.env["account.tax"]
        for nome, aliquota, tributo, seq in (("CBS", 4.16, "cbs", 10),
                                             ("IBS UF", 0.02, "ibs_uf", 11),
                                             ("IBS Mun", 0.02, "ibs_mun", 12)):
            grupo = cls.env["account.tax.group"].create({
                "name": "%s (prova)" % nome, "company_id": cls.empresa.id,
                "country_id": (cls.empresa.account_fiscal_country_id
                               or cls.empresa.country_id).id})
            imposto = cls._imposto("%s (prova)" % nome, aliquota, tributo,
                                   pernas=((100, conta),))
            imposto.write({"is_base_affected": False, "sequence": seq,
                           "tax_group_id": grupo.id})
            cls.reforma |= imposto

    def _cbs(self, move):
        return round(sum(abs(l.balance) for l in move.line_ids
                         if l.tax_line_id.gz_nfse_tributo == "cbs"), 2)

    @freeze_time("2026-12-10 13:00:00")
    def test_t62_estorno_espelha_a_fatura(self):
        fatura = self._fatura(valor=38739.22, data=date(2026, 12, 10),
                              impostos=self.iss | self.reforma)
        self.assertEqual(self._cbs(fatura), 1563.21, "o motor em round_globally")
        # O acerto do centavo (o que o `_gz_rt_preparar_fatura` faz no ramo), à mão:
        totais = fatura.tax_totals
        for subtotal in totais["subtotals"]:
            for grupo in subtotal["tax_groups"]:
                if grupo["id"] == self.reforma.filtered(
                        lambda t: t.gz_nfse_tributo == "cbs").tax_group_id.id:
                    grupo["tax_amount_currency"] = 1563.20
        fatura.tax_totals = totais
        self.assertEqual(self._cbs(fatura), 1563.20)
        fatura.action_post()
        self.assertEqual(self._cbs(fatura), 1563.20)
        nc = fatura._gz_estornar_via_wizard("prova", lancar=True)
        self.assertEqual(self._cbs(nc), 1563.20, "o estorno espelha a fatura")
        self.assertEqual(nc.amount_total, fatura.amount_total)
        self.assertEqual(fatura.amount_residual, 0.0, "o cliente zera")
