# -*- coding: utf-8 -*-
"""Dias úteis com os feriados nacionais — uma função só para a suíte (Q9, ENG-05, 11/11/2026).

Antes, quatro cópias: duas da clínica sem feriado ("segunda a sexta"), a do gz_addons com feriado
só quando a biblioteca workalendar estava instalada (no ambiente de teste não está: os testes de
feriado de lá eram pulados) e fallbacks no gz_automation/gz_mcp. O defeito que a clínica via: o
prazo de "5 dias úteis" e o "o gestor responde até…" caíam num feriado (20/11, 02/11…).

Aqui: cálculo próprio (Páscoa pelo algoritmo de Meeus/Jones/Butcher), sem dependência Python.
"""
from datetime import date, datetime

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_dias_uteis")
class TestDiasUteis(TransactionCase):

    def _du(self):
        from odoo.addons.gz_base import dias_uteis
        return dias_uteis

    def test_feriados_nacionais_civis_de_2026(self):
        du = self._du()
        esperados = {date(2026, 1, 1), date(2026, 4, 3), date(2026, 4, 21), date(2026, 5, 1),
                     date(2026, 9, 7), date(2026, 10, 12), date(2026, 11, 2), date(2026, 11, 15),
                     date(2026, 11, 20), date(2026, 12, 25)}
        self.assertEqual(set(du.feriados(2026, bancario=False)), esperados)

    def test_bancario_soma_carnaval_cinzas_corpus_christi_e_31_12(self):
        du = self._du()
        extras = set(du.feriados(2026, bancario=True)) - set(du.feriados(2026, bancario=False))
        self.assertEqual(extras, {date(2026, 2, 16), date(2026, 2, 17), date(2026, 2, 18),
                                  date(2026, 6, 4), date(2026, 12, 31)})

    def test_pascoa_de_outros_anos(self):
        du = self._du()
        # Sexta-feira Santa: 2025 → 18/04; 2027 → 26/03; 2028 → 14/04
        for ano, sexta in ((2025, date(2025, 4, 18)), (2027, date(2027, 3, 26)),
                           (2028, date(2028, 4, 14))):
            with self.subTest(ano=ano):
                self.assertIn(sexta, du.feriados(ano, bancario=False))

    def test_dia_util(self):
        du = self._du()
        self.assertTrue(du.dia_util(date(2026, 8, 10)))
        self.assertFalse(du.dia_util(date(2026, 8, 8)), "sábado")
        self.assertFalse(du.dia_util(date(2026, 11, 20)), "Consciência Negra (Lei 14.759/2023)")
        self.assertTrue(du.dia_util(date(2026, 2, 17), bancario=False), "Carnaval: ponto facultativo")
        self.assertFalse(du.dia_util(date(2026, 2, 17), bancario=True))
        self.assertEqual(du.dia_util("2026-08-10"), True)
        self.assertEqual(du.dia_util(datetime(2026, 9, 7, 14, 0)), False)
        self.assertFalse(du.dia_util(None))

    def test_somar_dias_uteis_pula_o_feriado(self):
        du = self._du()
        # sexta 13/11/2026 + 5 dias úteis: 16, 17, 18, 19, (20 é feriado) 23
        self.assertEqual(du.somar_dias_uteis(date(2026, 11, 13), 5), date(2026, 11, 23))
        # sexta 30/10 + 1: segunda 02/11 é Finados → terça 03/11
        self.assertEqual(du.somar_dias_uteis(date(2026, 10, 30), 1), date(2026, 11, 3))
        self.assertEqual(du.somar_dias_uteis(date(2026, 8, 10), 0), date(2026, 8, 10))

    def test_proximo_motivo_e_contagem(self):
        du = self._du()
        # o padrão é o civil (feriados nacionais); o bancário é pedido
        self.assertEqual(du.proximo_dia_util(date(2026, 2, 14)), date(2026, 2, 16))
        self.assertEqual(du.proximo_dia_util(date(2026, 2, 14), bancario=True), date(2026, 2, 19))
        self.assertEqual(du.motivo_nao_util(date(2026, 8, 8)), "sábado")
        self.assertIn("Carnaval", du.motivo_nao_util(date(2026, 2, 17), bancario=True))
        self.assertEqual(du.motivo_nao_util(date(2026, 2, 17)), "")
        self.assertEqual(du.motivo_nao_util(date(2026, 11, 20)), "Consciência Negra")
        self.assertEqual(du.motivo_nao_util(date(2026, 8, 10)), "")
        self.assertLess(du.dias_uteis_entre(date(2026, 2, 1), date(2026, 2, 28), bancario=True),
                        du.dias_uteis_entre(date(2026, 2, 1), date(2026, 2, 28)))
        self.assertEqual(du.dias_uteis_entre(date(2026, 8, 10), date(2026, 8, 1)), 0)
