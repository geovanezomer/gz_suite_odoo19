# -*- coding: utf-8 -*-
"""Painel: período dos cards de resultado e card de saldo em banco
(01/10/2026)."""
from datetime import date

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_painel")
class TestPainelPeriodo(TransactionCase):

    def setUp(self):
        super().setUp()
        self.Painel = self.env["gz.painel.financeiro"]

    def test_dia_1_abre_no_mes_anterior(self):
        per = self.Painel._gz_periodo(None, date(2026, 10, 1))
        self.assertEqual(per["chave"], "anterior")
        self.assertEqual(per["rotulo"], "setembro/2026")
        self.assertEqual((per["inicio"], per["fim"]), (date(2026, 9, 1), date(2026, 9, 30)))
        self.assertFalse(per["em_andamento"])

    def test_dia_6_abre_no_mes_atual(self):
        per = self.Painel._gz_periodo(None, date(2026, 10, 6))
        self.assertEqual(per["chave"], "atual")
        self.assertEqual((per["inicio"], per["fim"]), (date(2026, 10, 1), date(2026, 10, 6)))
        self.assertTrue(per["em_andamento"])

    def test_dia_de_corte_e_parametro(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_fin.painel_dia_corte", "10")
        self.assertEqual(self.Painel._gz_periodo(None, date(2026, 10, 8))["chave"], "anterior")
        self.assertEqual(self.Painel._gz_periodo(None, date(2026, 10, 10))["chave"], "anterior")
        self.assertEqual(self.Painel._gz_periodo(None, date(2026, 10, 11))["chave"], "atual")

    def test_mes_especifico_e_futuro(self):
        per = self.Painel._gz_periodo("2026-08", date(2026, 10, 1))
        self.assertEqual(per["rotulo"], "agosto/2026")
        self.assertEqual(per["fim"], date(2026, 8, 31))
        self.assertEqual(self.Painel._gz_periodo("2030-01", date(2026, 10, 1))["chave"], "atual")

    def test_cards_iguais_a_dre_gerencial_gpr_setembro(self):
        per = self.Painel._gz_periodo("2026-09", date(2026, 10, 1))
        ind = self.Painel._gz_indicadores([9], date(2026, 10, 1), [], per)
        dre = self.env["gz.relatorio.gerencial"].gz_dre([9], date(2026, 9, 1), date(2026, 9, 30))
        valor = {l["chave"]: l["grupo"] for l in dre["linhas"]}
        self.assertAlmostEqual(ind["receita"]["valor"], valor["REC"], places=2)
        self.assertAlmostEqual(ind["resultado"]["valor"], valor["=RP"], places=2)
        self.assertAlmostEqual(ind["despesa"]["valor"], valor["REC"] - valor["=RP"], places=2)
        self.assertEqual(ind["receita"]["rotulo"], "Receita de setembro/2026")
        if abs(valor["REC"] - 39314.19) > 0.005:
            self.skipTest("dados de setembro da GPR mudaram desde a auditoria")
        self.assertAlmostEqual(ind["receita"]["valor"], 39314.19, places=2)

    def test_mes_atual_sem_lancamento_nunca_menos_100(self):
        per = self.Painel._gz_periodo("atual", date(2026, 10, 1))
        ind = self.Painel._gz_indicadores([1], date(2026, 10, 1), [], per)
        for chave in ("receita", "despesa"):
            if not ind[chave]["valor"]:
                self.assertIsNone(ind[chave]["variacao"], "mês em andamento, não −100%")
            self.assertNotEqual(ind[chave]["variacao"], -100.0)
        self.assertIn("em andamento", ind["receita"]["nota"])

    def test_saldo_em_banco_e_identidade_do_total(self):
        ind = self.Painel._gz_indicadores([1], date(2026, 10, 1), [],
                                          self.Painel._gz_periodo(None, date(2026, 10, 1)))
        banco, caixa, total = (ind["saldo_banco"]["valor"], ind["saldo"]["valor"],
                               ind["saldo_disponivel"]["valor"])
        diarios = self.env["account.journal"].sudo().search_count(
            [("type", "=", "bank"), ("company_id", "=", 1)])
        if diarios <= 3:     # o card mostra no máximo três contas
            self.assertAlmostEqual(sum(c["valor"] for c in ind["saldo_banco"]["linhas"]), banco,
                                   places=2, msg="as contas somam o card")
        transito = self.Painel._gz_em_transito([1])
        self.assertAlmostEqual(banco + caixa + transito, total, places=2,
                               msg="banco + caixa (+ a conciliar) = total disponível")
        self.assertIn("Banco", ind["saldo_disponivel"]["nota"])
        self.assertIn("Saldo contábil das contas bancárias", ind["saldo_banco"]["nota"])

    def test_janela_de_tres_meses(self):
        per = self.Painel._gz_periodo("3", date(2026, 10, 2))
        self.assertEqual((per["inicio"], per["fim"]), (date(2026, 8, 1), date(2026, 10, 2)))
        self.assertIn("últimos 3 meses", per["rotulo"])
        self.assertEqual(self.Painel._gz_periodo_comparacao(per),
                         (date(2026, 5, 1), date(2026, 7, 2)), "janela anterior de mesmo tamanho")
        dados = self.Painel.get_painel_data(periodo="3")
        self.assertEqual(dados["meses"], 3, "o gráfico segue a janela")
        self.assertIn("últimos 3 meses", dados["indicadores"]["receita"]["rotulo"])

    def test_varias_empresas_sem_lista_de_contas(self):
        bancos = self.Painel._gz_bancos([1, 7, 8])
        self.assertEqual(bancos["contas"], [], "com várias empresas, só o total")
