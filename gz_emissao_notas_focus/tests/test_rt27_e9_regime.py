# -*- coding: utf-8 -*-
"""RT27 E9 — regime da nota, critério NFS-e, CBS nativa e bloqueio Q2 (T49–T54, FATES).

O regime é do dono `_gz_rt_regime_da_nota()`; a CBS/IBS entra pelo `_post` (rede) e pelo
`_get_computed_taxes` (tela). Q2: competência 2027 numa empresa regular com o botão desligado não
emite — é a única mudança com o botão desligado em relação ao grupo A.
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import freeze_time, tagged

from .rt27_comum import Rt27Botao


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e9")
class TestRt27Regime(Rt27Botao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.perfil.description_template = "Serviços de {competencia} — {cooperativa}"

    def _tributos(self, fatura):
        return set(fatura.line_ids.tax_line_id.mapped("gz_nfse_tributo"))

    def _codigos(self, fatura):
        return {c for c, _m in fatura._gz_pendencias_emissao()}

    # ── T49 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t49_competencia_2026_regra_2026(self):
        self._ligar()
        fatura = self._fatura(data=date(2027, 1, 5), taxable_supply_date=date(2026, 12, 31),
                              gz_rt_total_contratado=29494.19)
        self.assertEqual(fatura._gz_rt_regime_da_nota(), "2026")
        fatura.action_post()
        self.assertEqual(fatura.gz_rt_regime_aplicado, "2026")
        self.assertFalse(self._tributos(fatura) & {"cbs", "ibs_uf", "ibs_mun"})
        self.assertEqual(fatura.invoice_line_ids.price_unit, 29494.19, "preço = total")
        self.assertEqual(fatura.gz_rt_faixa, "Regra 2026")

    # ── T50 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t50_competencia_2027_regra_2027(self):
        self._ligar()
        fatura = self._fatura(data=date(2027, 1, 5), gz_rt_total_contratado=29494.19)
        self.assertEqual(fatura._gz_rt_regime_da_nota(), "2027")
        self.assertTrue(fatura.gz_rt_embutida)
        self.assertIn("Regra 2027", fatura.gz_rt_faixa)
        fatura.action_post()
        self.assertEqual(fatura.gz_rt_regime_aplicado, "2027")
        self.assertEqual(self._tributos(fatura) & {"cbs", "ibs_uf", "ibs_mun"},
                         {"cbs", "ibs_uf", "ibs_mun"})

    def test_data_de_inicio_posterior(self):
        self._ligar()
        self.empresa.gz_rt_data_inicio = date(2027, 3, 1)
        fatura = self._fatura(data=date(2027, 2, 10))
        self.assertEqual(fatura._gz_rt_regime_da_nota(), "2026")
        self.assertNotIn("rt.desligado", self._codigos(fatura), "ligada: Q2 não se aplica")

    # ── T51 (Q2) ──────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t51_botao_desligado_bloqueia_competencia_2027(self):
        fatura = self._fatura(data=date(2027, 1, 5))
        fatura.action_post()
        self.assertEqual(fatura.gz_rt_regime_aplicado, "2026")
        self.assertIn("rt.desligado", self._codigos(fatura))
        self.assertIn("Ligue a Reforma Tributária 2027", fatura.l10n_br_fiscal_pendencias)
        with self.assertRaises(UserError) as erro:
            fatura._prepare_nfse_payload()
        self.assertIn("Ligue a Reforma Tributária 2027", str(erro.exception))

    @freeze_time("2027-01-05 13:00:00")
    def test_q2_nao_vale_para_competencia_2026_nem_simples(self):
        dezembro = self._fatura(data=date(2027, 1, 5), taxable_supply_date=date(2026, 12, 31))
        self.assertNotIn("rt.desligado", self._codigos(dezembro))
        self.empresa.l10n_br_tax_regime = "simples"
        janeiro = self._fatura(data=date(2027, 1, 5))
        self.assertNotIn("rt.desligado", self._codigos(janeiro))

    # ── T52 ───────────────────────────────────────────────────────────
    def test_t52_ligar_uma_empresa_nao_liga_outra(self):
        outra = self.env["res.company"].create({
            "name": "ICA RT27 (E9)", "country_id": self.env.ref("base.br").id,
            "l10n_br_tax_regime": "real"})
        self._ligar()
        self.assertFalse(outra.gz_rt_ativo)
        self.assertFalse(outra.gz_rt_tax_cbs_id)
        self.assertEqual(outra.gz_rt_regime_ibscbs, "regular")

    # ── T53 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t53_aliquota_do_imposto_diferente_da_vigencia(self):
        self._ligar()
        self.vigencia_2027.cbs = 9.0          # o contador corrigiu a vigência; o imposto ficou
        fatura = self._fatura(data=date(2027, 1, 5), gz_rt_total_contratado=29494.19)
        self.assertIn("rt.aliquota", self._codigos(fatura))
        with self.assertRaises(UserError) as erro:
            fatura.action_post()
        self.assertIn("alíquota dos impostos da reforma", str(erro.exception))
        self.empresa.gz_rt_ativo = False
        self._ligar()                          # religar atualiza a alíquota (3,6%)
        self.assertAlmostEqual(self.empresa.gz_rt_tax_cbs_id.amount, 3.6, places=4)
        self.assertNotIn("rt.aliquota", self._codigos(fatura))

    # ── T54 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t54_regime_mudou_depois_de_lancar(self):
        self._ligar()
        fatura = self._fatura(data=date(2027, 1, 5), gz_rt_total_contratado=29494.19)
        fatura.action_post()
        self.assertNotIn("rt.regime_mudou", self._codigos(fatura))
        self.empresa.gz_rt_ativo = False
        self.assertIn("rt.regime_mudou", self._codigos(fatura))
        with self.assertRaises(UserError):
            fatura._prepare_nfse_payload()

    # ── FATES (BUG-04) com o botão ligado ─────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_fates_sem_cbs(self):
        self._ligar()
        repasse = self._fatura(data=date(2027, 1, 5), perfil=False,
                               impostos=self.csll_ret | self.irrf_ret)
        repasse.l10n_br_fiscal_profile_id = False
        repasse.l10n_br_service_code = False
        repasse.action_post()
        self.assertFalse(self._tributos(repasse) & {"cbs", "ibs_uf", "ibs_mun"})
        self.assertEqual(self._tributos(repasse), {"csll_ret", "irrf_ret"})
        self.assertEqual(repasse.date, date(2027, 1, 5))
        self.assertFalse(repasse.gz_rt_faixa)

    # ── tela: `_get_computed_taxes` ───────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_imposto_do_produto_ja_traz_cbs(self):
        self._ligar()
        self.produto.taxes_id = self.iss | self.csll_ret
        fatura = self._fatura(data=date(2027, 1, 5), linhas=[
            (0, 0, {"product_id": self.produto.id, "quantity": 1, "price_unit": 1000.0})])
        self.assertEqual(set(fatura.invoice_line_ids.tax_ids.mapped("gz_nfse_tributo")),
                         {"iss", "csll_ret", "cbs", "ibs_uf", "ibs_mun"})

    @freeze_time("2027-01-05 13:00:00")
    def test_desligar_tira_os_impostos_do_rascunho(self):
        self._ligar()
        fatura = self._fatura(data=date(2027, 1, 5), impostos=self.iss | self._rt_impostos())
        self.empresa.gz_rt_ativo = False
        fatura.action_post()
        self.assertFalse(self._tributos(fatura) & {"cbs", "ibs_uf", "ibs_mun"})
        self.assertIn("impostos da reforma", " ".join(fatura.message_ids.mapped("body")))
