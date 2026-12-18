# -*- coding: utf-8 -*-
"""RT27 E7 — retenções por data: PIS/COFINS retidos saem das NFS-e emitidas a partir de 2027.

LC 214, art. 509 (+ arts. 542 e 544, III): a retenção de PIS/COFINS acaba para PAGAMENTOS a
partir de 01/01/2027; no Odoo, o proxy é a EMISSÃO ≥ 01/01/2027 (decisão Q4 do dono: vale com o
botão desligado). A nota de 2026 paga em 2027 é da conciliação (pendência do `gz_conciliacao`).

Vermelho contra 19.0.18.12.0: T33 — a fatura de 05/01/2027 criada por código (sem onchange)
saía com PIS/COFINS retidos, `tipo_retencao_pis_cofins` "3" e CST "01".
"""
from datetime import date

from odoo.tests import freeze_time, tagged

from .rt27_comum import Rt27Comum


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e7")
class TestRt27Retencoes(Rt27Comum):

    def _tributos(self, fatura):
        return set(fatura.invoice_line_ids.tax_ids.mapped("gz_nfse_tributo"))

    # ── T33 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t33_emitida_em_2027_sem_pis_cofins(self):
        fatura = self._fatura(data=date(2027, 1, 5), taxable_supply_date=date(2026, 12, 31))
        fatura.action_post()
        self.assertEqual(self._tributos(fatura), {"iss", "csll_ret", "irrf_ret"})
        self.assertAlmostEqual(fatura.amount_total, round(29494.19 - 294.94 - 442.41, 2),
                               places=2)
        payload = fatura._prepare_nfse_payload()
        self.assertEqual(payload["tipo_retencao_pis_cofins"], "8", "só a CSLL")
        self.assertEqual(payload["valor_csll"], "294.94", "vRetCSLL = só a CSLL")
        self.assertEqual(payload["valor_irrf"], "442.41")
        self.assertEqual(payload["situacao_tributaria_pis_cofins"], "00",
                         "CST do parâmetro (padrão 00), não o 01 do perfil")
        self.assertEqual(payload["data_competencia"], "2026-12-31", "a regra de 2026 na DPS")
        texto = " ".join(fatura.message_ids.mapped("body"))
        self.assertIn("PIS e COFINS retidos foram retirados", texto)

    @freeze_time("2027-01-05 13:00:00")
    def test_cst_vem_do_parametro(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_fiscal.cst_pis_cofins_sem_retencao", "08")
        # Competência 12/2026 emitida em 2027: a regra das retenções é da EMISSÃO (Q4); com
        # competência 2027 a empresa regular precisaria da reforma ligada (Q2, grupo B).
        fatura = self._fatura(data=date(2027, 1, 5), taxable_supply_date=date(2026, 12, 31))
        fatura.action_post()
        self.assertEqual(fatura._prepare_nfse_payload()["situacao_tributaria_pis_cofins"], "08")

    @freeze_time("2027-01-05 13:00:00")
    def test_onchange_do_produto_ja_tira(self):
        """`_get_computed_taxes`: os impostos do produto já entram sem PIS/COFINS retidos."""
        self.produto.taxes_id = self.iss | self.retencoes
        fatura = self._fatura(data=date(2027, 1, 5), linhas=[
            (0, 0, {"product_id": self.produto.id, "quantity": 1, "price_unit": 1000.0})])
        self.assertEqual(self._tributos(fatura), {"iss", "csll_ret", "irrf_ret"})

    # Relógio fixo: a regra lê o hoje da unidade (RT27 fase 1); sem isto, o teste muda sozinho
    # em 01/01/2027.
    @freeze_time("2026-12-10 13:00:00")
    def test_emitida_em_2026_continua_igual(self):
        fatura = self._fatura(data=date(2026, 12, 10))
        fatura.action_post()
        self.assertEqual(self._tributos(fatura),
                         {"iss", "pis_ret", "cofins_ret", "csll_ret", "irrf_ret"})
        self.assertEqual(fatura._gz_bloco_pis_cofins_retencoes()["tipo_retencao_pis_cofins"], "3")

    # ── T34 ───────────────────────────────────────────────────────────
    def test_t34_estorno_em_2027_espelha_a_origem(self):
        with freeze_time("2026-12-10 13:00:00"):
            fatura = self._fatura(data=date(2026, 12, 10))
            fatura.action_post()
        with freeze_time("2027-01-05 13:00:00"):
            estorno = fatura._gz_estornar_via_wizard("teste RT27", lancar=True)
        self.assertEqual(self._tributos(estorno),
                         {"iss", "pis_ret", "cofins_ret", "csll_ret", "irrf_ret"})
        self.assertAlmostEqual(estorno.amount_total, fatura.amount_total, places=2)

    # ── T35 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t35_csll_de_dez_reais_continua_retida(self):
        fatura = self._fatura(valor=1000.0, data=date(2027, 1, 5))
        fatura.action_post()
        v = fatura._gz_valores_fiscais()
        self.assertEqual(v["soma"]["csll_ret"], 10.0, "parâmetro da dispensa desligado")
        self.assertEqual(v["soma"]["irrf_ret"], 15.0)

    @freeze_time("2027-01-05 13:00:00")
    def test_dispensa_da_csll_ligada_vale_sobre_o_valor_retido(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_fiscal.dispensa_csll_ate_10", "1")
        pequena = self._fatura(valor=1000.0, data=date(2027, 1, 5))
        pequena.action_post()
        self.assertEqual(self._tributos(pequena), {"iss", "irrf_ret"},
                         "CSLL retida de R$ 10,00: dispensada; IRRF nunca")
        grande = self._fatura(valor=1001.00, data=date(2027, 1, 5))   # CSLL 10,01
        grande.action_post()
        self.assertIn("csll_ret", self._tributos(grande))

    # ── T36 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t36_repasse_fates_intacto(self):
        fatura = self._fatura(data=date(2027, 1, 5), perfil=False)
        fatura.action_post()
        self.assertEqual(self._tributos(fatura),
                         {"iss", "pis_ret", "cofins_ret", "csll_ret", "irrf_ret"})
        self.assertEqual(fatura.date, date(2027, 1, 5))
        self.assertNotIn("cbs", self._tributos(fatura))
