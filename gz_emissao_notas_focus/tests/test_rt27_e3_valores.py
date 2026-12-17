# -*- coding: utf-8 -*-
"""RT27 E3 — valores fiscais com CBS/IBS por fora e payload enxuto (FOCUS-2/3).

CBS/IBS aqui são impostos de TESTE montados na mão (fora do preço, uma perna, campo técnico
cbs/ibs_uf/ibs_mun): o botão que os cria é do grupo B (E8). O que se testa é a soma: o total da
nota (``total_nf`` = líquido + CBS + IBS) fecha com a fatura, e o payload não leva valor de
IBS/CBS. Os números exatos da base (``vServ − ISS``) são do motor e conferidos no grupo B (T55).

Vermelhos contra 19.0.18.12.0: T16 (a checagem comparava o LÍQUIDO com o total da fatura e
recusava toda nota de 2027 com CBS — "não fecha"; e o payload levava `cbs_valor`).
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import freeze_time, tagged

from .rt27_comum import Rt27Botao


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e3")
class TestRt27Valores(Rt27Botao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Conta = cls.env["account.account"]
        cls.conta_cbs = Conta.create({"name": "CBS a recolher (RT27)", "code": "201010917",
                                      "account_type": "liability_current"})
        cls.cbs = cls._rt_imposto("CBS (RT27)", 4.16, "cbs")
        cls.ibs_uf = cls._rt_imposto("IBS UF (RT27)", 0.02, "ibs_uf")
        cls.ibs_mun = cls._rt_imposto("IBS Mun (RT27)", 0.02, "ibs_mun")
        cls.reforma = cls.cbs | cls.ibs_uf | cls.ibs_mun

    @classmethod
    def _rt_imposto(cls, nome, percentual, tributo):
        imposto = cls._imposto(nome, percentual, tributo,
                               pernas=((100, cls.conta_cbs),))
        imposto.write({"is_base_affected": False, "sequence": 20})
        return imposto

    def _fatura_2027(self):
        return self._fatura(
            valor=28339.63, data=date(2027, 1, 5),
            impostos=self.iss | self.csll_ret | self.irrf_ret | self.reforma)

    @freeze_time("2027-01-05 13:00:00")
    def test_t15_total_nf_fecha_com_a_fatura(self):
        fatura = self._fatura_2027()
        v = fatura._gz_valores_fiscais()
        cbs_linha = fatura.line_ids.filtered(lambda l: l.tax_line_id == self.cbs)
        self.assertTrue(cbs_linha)
        self.assertEqual(v["soma"]["cbs"], round(abs(cbs_linha.balance), 2))
        self.assertGreater(v["soma"]["ibs_uf"], 0)
        self.assertEqual(v["base_ibs_cbs"], round(abs(cbs_linha.tax_base_amount), 2),
                         "com CBS lançada, a base é a do motor")
        self.assertEqual(v["liquido"], round(28339.63 - 283.40 - 425.09, 2))
        self.assertAlmostEqual(v["total_nf"], fatura.amount_total, places=2)
        self.assertAlmostEqual(v["total_nf"], v["liquido"] + v["cbs_ibs"], places=2)

    @freeze_time("2027-01-05 13:00:00")
    def test_t16_payload_2027_sem_valores_de_ibs_cbs(self):
        # Grupo B: competência 2027 numa empresa regular só emite com a reforma LIGADA (Q2). O
        # cliente com aditivo "por fora" mantém o preço da linha (28.339,63) como serviço; os
        # impostos de CBS/IBS passam a ser os da empresa (o `_post` troca os de teste por eles).
        self._ligar()
        self.cliente.with_company(self.empresa).gz_rt_cbs_por_fora = True
        self.perfil.description_template = "Serviços de {competencia} para {cooperativa}"
        fatura = self._fatura_2027()
        fatura.action_post()
        self.assertEqual(fatura.gz_rt_regime_aplicado, "2027")
        self.assertEqual(fatura.invoice_line_ids.tax_ids.filtered(
            lambda t: t.gz_nfse_tributo in ("cbs", "ibs_uf", "ibs_mun")), self._rt_impostos())
        payload = fatura._prepare_nfse_payload()
        self.assertEqual(payload["valor_servico"], 28339.63)
        self.assertEqual(payload["valor_csll"], "283.40", "vRetCSLL = só a CSLL")
        self.assertEqual(payload["valor_irrf"], "425.09")
        self.assertEqual(payload["tipo_retencao_pis_cofins"], "8", "só a CSLL retida")
        self.assertIn("situacao_tributaria_pis_cofins", payload, "CST sempre enviado")
        self.assertEqual(payload["ibs_cbs_classificacao_tributaria"], "200029")
        self.assertEqual(payload["ibs_cbs_situacao_tributaria"], "200")
        for chave in ("ibs_cbs_base_calculo", "cbs_aliquota", "cbs_valor", "ibs_uf_aliquota",
                      "ibs_uf_valor", "ibs_mun_aliquota", "ibs_mun_valor", "ibs_valor_total"):
            self.assertNotIn(chave, payload)

    @freeze_time("2027-01-05 13:00:00")
    def test_t17_sem_a_perna_de_cbs_nao_fecha(self):
        fatura = self._fatura_2027()
        self.cbs.gz_nfse_tributo = False
        with self.assertRaisesRegex(UserError, "não fecha com a fatura"):
            fatura._gz_bloco_pis_cofins_retencoes()

    def test_2026_identico(self):
        """Sem CBS/IBS na fatura: total_nf = líquido; base = serviço − ISS (NT 009)."""
        fatura = self._fatura()
        v = fatura._gz_valores_fiscais()
        self.assertEqual(v["cbs_ibs"], 0.0)
        self.assertEqual(v["total_nf"], v["liquido"])
        self.assertEqual(v["base_ibs_cbs"], 28609.36)
        self.assertAlmostEqual(v["liquido"], fatura.amount_total, places=2)
        self.assertEqual(fatura._gz_ibs_cbs_previsto()["ibs_cbs_base_calculo"], 28609.36)

    def test_bloco_sem_vigencia_continua_com_cst(self):
        """Sem vigência na competência, CST e cClassTrib continuam indo (antes, o bloco sumia)."""
        fatura = self._fatura(data=date(2019, 6, 10))
        self.assertEqual(fatura._gz_bloco_ibs_cbs(), {
            "ibs_cbs_situacao_tributaria": "200", "ibs_cbs_classificacao_tributaria": "200029"})
        self.assertEqual(fatura._gz_ibs_cbs_previsto(), {})
