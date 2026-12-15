# -*- coding: utf-8 -*-
"""Testes do painel de fluxo projetado.

Foco nos dois acréscimos: ponto mínimo de caixa e prontidão dos dados.

Por que o ponto mínimo importa
------------------------------
O saldo ao FIM do período esconde o furo do meio. Com 50 mil hoje, 200 mil
a receber no dia 28 e 180 mil a pagar no dia 10, o saldo final é
confortável — e no dia 10 o caixa fura. O teste principal reproduz
exatamente esse cenário.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_financeiro_br --stop-after-init
"""
from datetime import date, timedelta

from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestPontoMinimo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Relatorio = cls.env["gz.fluxo.projetado.report"]
        cls.hoje = date.today()

    def _curva(self, movimentos, saldo_inicial=50000.0, dias=60):
        """Monta uma projeção diária, como o painel faz.

        :param movimentos: {deslocamento_em_dias: valor}
        """
        pontos, saldo = [], saldo_inicial
        for i in range(dias):
            saldo += movimentos.get(i, 0.0)
            pontos.append({
                "data": (self.hoje + timedelta(days=i)).isoformat(),
                "saldo": saldo,
            })
        return pontos

    # ── O cenário que motivou o indicador ─────────────────────────────

    def test_saldo_final_confortavel_esconde_o_furo(self):
        curva = self._curva({10: -180000.0, 28: 200000.0})
        r = self.Relatorio._gz_ponto_minimo(curva, 50000.0, self.hoje)

        self.assertGreater(curva[-1]["saldo"], 0,
                           "O cenário exige saldo final positivo.")
        self.assertLess(r["valor"], 0,
                        "E o ponto mínimo tem de revelar o furo.")
        self.assertTrue(r["negativo"])
        self.assertEqual(r["dias_ate"], 10)

    def test_caixa_saudavel_nao_marca_negativo(self):
        curva = self._curva({i: 100.0 for i in range(60)})
        r = self.Relatorio._gz_ponto_minimo(curva, 50000.0, self.hoje)
        self.assertFalse(r["negativo"])
        self.assertIsNone(r["runway_dias"])

    # ── Runway ────────────────────────────────────────────────────────

    def test_runway_conta_ate_o_primeiro_dia_negativo(self):
        """Não até o ponto mínimo: o que interessa é quando acaba.

        Depois disso a curva pode subir de novo sem que o problema tenha
        deixado de existir.
        """
        curva = self._curva({5: -60000.0, 20: -30000.0, 40: 200000.0})
        r = self.Relatorio._gz_ponto_minimo(curva, 50000.0, self.hoje)
        self.assertEqual(r["runway_dias"], 5)
        # O mínimo é mais fundo e vem depois.
        self.assertGreater(r["dias_ate"], r["runway_dias"])

    def test_sem_runway_devolve_none_e_nao_o_horizonte(self):
        """Dizer "60 dias de fôlego" quando não se olhou além é mentir."""
        curva = self._curva({})
        r = self.Relatorio._gz_ponto_minimo(curva, 50000.0, self.hoje)
        self.assertIsNone(r["runway_dias"])
        self.assertFalse(r["runway_data"])

    def test_caixa_ja_negativo_hoje(self):
        curva = self._curva({}, saldo_inicial=-5000.0)
        r = self.Relatorio._gz_ponto_minimo(curva, -5000.0, self.hoje)
        self.assertTrue(r["negativo"])
        self.assertEqual(r["runway_dias"], 0)

    # ── Bordas ────────────────────────────────────────────────────────

    def test_projecao_vazia_nao_quebra(self):
        r = self.Relatorio._gz_ponto_minimo([], 1234.0, self.hoje)
        self.assertEqual(r["valor"], 1234.0)
        self.assertFalse(r["data"])
        self.assertIsNone(r["runway_dias"])

    def test_data_vem_formatada_para_a_tela(self):
        curva = self._curva({3: -100000.0})
        r = self.Relatorio._gz_ponto_minimo(curva, 50000.0, self.hoje)
        self.assertRegex(r["data"], r"^\d{2}/\d{2}/\d{4}$")

    # ── Prontidão ─────────────────────────────────────────────────────

    def test_prontidao_devolve_estrutura_esperada(self):
        r = self.Relatorio._gz_prontidao(
            [self.env.company.id], self.hoje,
            self.hoje + timedelta(days=60))
        self.assertIn("itens", r)
        self.assertIn("tem_alta", r)
        self.assertIn("total", r)
        self.assertEqual(r["total"], len(r["itens"]))

    def test_cada_item_traz_dominio_para_o_drill_down(self):
        """Aviso sem caminho para o dado é aviso que ninguém resolve."""
        r = self.Relatorio._gz_prontidao(
            [self.env.company.id], self.hoje,
            self.hoje + timedelta(days=60))
        for item in r["itens"]:
            self.assertTrue(item.get("model"), item["codigo"])
            self.assertIsInstance(item.get("domain"), list, item["codigo"])
            self.assertIn(item["gravidade"], ("alta", "media"))

    def test_tem_alta_acompanha_a_gravidade_dos_itens(self):
        r = self.Relatorio._gz_prontidao(
            [self.env.company.id], self.hoje,
            self.hoje + timedelta(days=60))
        esperado = any(i["gravidade"] == "alta" for i in r["itens"])
        self.assertEqual(r["tem_alta"], esperado)

    def test_dashboard_completo_traz_os_campos_novos(self):
        """Sem quebrar o que já existia — o card semanal continua lá."""
        dados = self.Relatorio.get_dashboard_data(dias=60)
        self.assertIn("ponto_minimo", dados)
        self.assertIn("prontidao", dados)
        # o que já existia:
        self.assertIn("semanas", dados)
        self.assertIn("kpis", dados)
        self.assertIn("projecao", dados)
        self.assertIn("vencimentos", dados)
        for semana in dados["semanas"]:
            self.assertIn("entradas_previstas", semana)
            self.assertIn("entradas_realizadas", semana)
