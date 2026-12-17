# -*- coding: utf-8 -*-
"""RT27 E2 — competência (F1): o mês do serviço, a `dCompet` da DPS e a data contábil.

Vermelhos contra 19.0.18.12.0 (só usam o que já existia: o payload, `_gz_competencia`, o campo
do core `taxable_supply_date`, `date` e `name`):

* T7 — a nota de dezembro emitida em janeiro saía com `data_competencia` = dia da emissão e
  `date` = data da fatura (FAT/2027);
* T8 — o campo não era preenchido;
* T10 — no cron sem fuso, depois das 21h, o "hoje" já era o dia seguinte (UTC).
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import freeze_time, tagged

from .rt27_comum import Rt27Comum


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e2")
class TestRt27Competencia(Rt27Comum):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Sem fuso no usuário: o caso do cron (o "hoje" do usuário vira UTC).
        cls.env.user.tz = False

    # ── T7 ────────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t7_dezembro_emitida_em_janeiro(self):
        fatura = self._fatura(data=date(2027, 1, 5), taxable_supply_date=date(2026, 12, 15))
        self.assertEqual(fatura.taxable_supply_date, date(2026, 12, 31), "normalizada no create")
        fatura.action_post()
        self.assertEqual(fatura.date, date(2026, 12, 31), "lançada no mês da competência")
        self.assertIn("/2026/", fatura.name, "numeração do ano do serviço (Q1)")
        payload = fatura._prepare_nfse_payload()
        self.assertEqual(payload["data_competencia"], "2026-12-31")

    # ── T8 ────────────────────────────────────────────────────────────
    @freeze_time("2027-01-04 13:00:00")
    def test_t8_competencia_padrao_e_e0015(self):
        # A vigência de 2027 é ativada pelo MCP em 02/01 (PLANO §6); sem ela, a obrigatoriedade
        # do IBS/CBS recusaria o payload antes da data de competência.
        self.env["gz.aliquota.ibscbs"].with_context(active_test=False).search(
            [("data_inicio", "=", "2027-01-01")]).write({"active": True, "cbs": 10.40})
        fatura = self._fatura(data=date(2027, 1, 4))
        self.assertEqual(fatura.taxable_supply_date, date(2027, 1, 31), "padrão: mês da fatura")
        fatura.action_post()
        self.assertEqual(fatura.date, date(2027, 1, 4), "mesmo mês: data da fatura")
        self.assertEqual(fatura._gz_data_competencia_dps(), date(2027, 1, 4),
                         "E0015: nunca depois da emissão")
        # Grupo B (Q2): competência 2027 numa empresa regular com a reforma DESLIGADA não emite
        # mais — o `min()` do payload é conferido acima, direto no dono (`_gz_data_competencia_dps`).
        with self.assertRaises(UserError) as erro:
            fatura._prepare_nfse_payload()
        self.assertIn("Ligue a Reforma Tributária 2027", str(erro.exception))

    # ── T9 ────────────────────────────────────────────────────────────
    @freeze_time("2027-02-05 13:00:00")
    def test_t9_janeiro_emitida_em_fevereiro(self):
        fatura = self._fatura(data=date(2027, 2, 5), taxable_supply_date=date(2027, 1, 31))
        fatura.action_post()
        self.assertEqual(fatura.date, date(2027, 1, 31))
        self.assertEqual(fatura._gz_data_competencia_dps(), date(2027, 1, 31))

    # ── T10 ───────────────────────────────────────────────────────────
    @freeze_time("2027-02-01 02:00:00")
    def test_t10_fuso_do_cron(self):
        """02:00 UTC de 01/02 = 23:00 de 31/01 em Brasília."""
        fatura = self._fatura(data=False)
        self.assertEqual(fatura._gz_competencia(), date(2027, 1, 31))
        fatura.action_post()
        self.assertEqual(fatura.invoice_date, date(2027, 1, 31), "o dia da unidade")
        self.assertEqual(fatura.taxable_supply_date, date(2027, 1, 31))

    @freeze_time("2027-02-01 02:00:00")
    def test_t10_competencia_digitada_sobrevive_ao_post_sem_data(self):
        fatura = self._fatura(data=False, taxable_supply_date=date(2026, 12, 1))
        fatura.action_post()
        self.assertEqual(fatura.taxable_supply_date, date(2026, 12, 31))
        self.assertEqual(fatura.date, date(2026, 12, 31))

    # ── T11 ───────────────────────────────────────────────────────────
    def test_t11_normalizacao_no_write_e_no_create(self):
        fatura = self._fatura(data=date(2027, 3, 10))
        self.assertEqual(fatura.taxable_supply_date, date(2027, 3, 31), "create sem competência")
        fatura.write({"taxable_supply_date": date(2027, 2, 10)})
        self.assertEqual(fatura.taxable_supply_date, date(2027, 2, 28))
        fatura.write({"taxable_supply_date": "2028-02-15"})
        self.assertEqual(fatura.taxable_supply_date, date(2028, 2, 29))
        self.assertEqual(fatura._gz_competencia(), date(2028, 2, 29))

    # ── T12 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t12_competencia_em_periodo_bloqueado(self):
        for campo in ("fiscalyear_lock_date", "sale_lock_date"):
            with self.subTest(campo=campo):
                fatura = self._fatura(data=date(2027, 1, 5),
                                      taxable_supply_date=date(2026, 12, 31))
                self.empresa.sudo().write({campo: date(2026, 12, 31)})
                # Antes (19.0.18.12.0): o core movia a data para janeiro em silêncio.
                with self.assertRaisesRegex(UserError, "período bloqueado"):
                    fatura.action_post()
                self.assertEqual(fatura.state, "draft")
                self.assertEqual(fatura.date, date(2026, 12, 31), "a data não foi movida")
                self.assertIn("período bloqueado", fatura._gz_bloqueio_competencia())
                self.empresa.sudo().write({campo: False})
                fatura.unlink()

    # ── T13 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t13_nota_de_credito_e_copia(self):
        fatura = self._fatura(data=date(2027, 1, 5), taxable_supply_date=date(2026, 12, 31))
        self.assertFalse(fatura.copy().taxable_supply_date, "copy=False")
        fatura.action_post()
        estorno = fatura._gz_estornar_via_wizard("teste RT27")
        self.assertEqual(estorno.move_type, "out_refund")
        self.assertFalse(estorno.taxable_supply_date, "NC sem competência própria")

    # ── FATES e balcão ────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_fatura_sem_perfil_nao_muda_a_data_contabil(self):
        """Repasse FATES: mesmo diário, sem perfil (BUG-04) — `date` = data da fatura."""
        fatura = self._fatura(data=date(2027, 1, 5), perfil=False,
                              taxable_supply_date=date(2026, 12, 31))
        self.assertFalse(fatura._gz_rt_aplica())
        fatura.action_post()
        self.assertEqual(fatura.date, date(2027, 1, 5))

    @freeze_time("2026-12-17 15:00:00")
    def test_balcao_do_dia_envia_o_dia(self):
        """Emissão rápida do Simples: fatura do dia → `dCompet` = hoje."""
        self.empresa.l10n_br_tax_regime = "simples"
        fatura = self._fatura(data=date(2026, 12, 17), impostos=self.env["account.tax"])
        self.assertEqual(fatura.taxable_supply_date, date(2026, 12, 31))
        self.assertEqual(fatura._gz_data_competencia_dps(), date(2026, 12, 17))
