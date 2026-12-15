# -*- coding: utf-8 -*-
"""1:N / N:1 combinations with a hard budget (§3.3 L5): never hangs."""
import time

from odoo.tests import BaseCase, tagged

from odoo.addons.gz_conciliacao.motor import combinacao as comb
from odoo.addons.gz_conciliacao.motor import tipos as t

from .test_motor_camadas import BETAMAQ, CNPJ_BETAMAQ, D, cand, cfg, linha, sugerir, uma

TXT = "TED RECEBIDA %s BETAMAQ" % CNPJ_BETAMAQ


@tagged('post_install', '-at_install', 'gzc', 'gzc_motor')
class TestMotorCombinacao(BaseCase):

    def test_atalho_mais_antigos(self):
        r = comb.combinar(500, [("a", 300), ("b", 200), ("c", 450)])
        self.assertEqual(r.atalho, ("a", "b"))

    def test_combinacao_unica(self):
        r = comb.combinar(350, [("a", 400), ("b", 250), ("c", 100)])
        self.assertIsNone(r.atalho)
        self.assertEqual(r.exatas, (("b", "c"),))
        self.assertFalse(r.esgotou)

    def test_para_na_segunda_solucao(self):
        r = comb.combinar(350, [("a", 250), ("b", 300), ("c", 100), ("d", 150), ("e", 200)])
        self.assertEqual(len(r.exatas), 2)
        self.assertEqual(r.exatas, (("a", "c"), ("d", "e")))

    def test_sinal_ignorado_e_tolerancia(self):
        r = comb.combinar(-351, [("a", -250), ("b", -100)], tol=1)
        self.assertEqual(r.atalho, ("a", "b"))

    def test_minimo_de_itens(self):
        r = comb.combinar(100, [("a", 100), ("b", 50), ("c", 50)])
        self.assertEqual(r.exatas, (("b", "c"),), "a single item is not a combination")
        r = comb.combinar(100, [("a", 100)], min_itens=1)
        self.assertEqual(r.atalho, ("a",))

    def test_orcamento_respeitado(self):
        itens = [(i, 1000 + i) for i in range(40)]
        r = comb.combinar(7, itens, max_itens=6, orcamento=50)
        self.assertLessEqual(r.avaliacoes, 50)
        itens = [(i, 1000) for i in range(20)]
        r = comb.combinar(12345, itens, max_itens=6, orcamento=50)
        self.assertTrue(r.esgotou)
        self.assertLessEqual(r.avaliacoes, 50)
        self.assertEqual(r.exatas, ())

    def test_pior_caso_nao_trava(self):
        """20 equal-sized items, unreachable target, default budget: bounded and fast."""
        itens = [(i, 1000 + (i % 3)) for i in range(20)]
        inicio = time.monotonic()
        r = comb.combinar(5999 + 10 ** 6, itens, max_itens=6, orcamento=20000)
        self.assertLess(time.monotonic() - inicio, 2.0)
        self.assertLessEqual(r.avaliacoes, 20000)
        inicio = time.monotonic()
        r = comb.combinar(5003, itens, max_itens=6, orcamento=20000)
        self.assertLess(time.monotonic() - inicio, 2.0)
        self.assertLessEqual(r.avaliacoes, 20000)

    def test_deterministico(self):
        itens = [(i, 100 * (i % 7 + 1)) for i in range(20)]
        self.assertEqual(comb.combinar(1500, itens), comb.combinar(1500, itens))

    # -- through the engine ----------------------------------------------------------
    def test_l5_1n_atalho_azul(self):
        s = uma([linha(valor=50000, texto=TXT)],
                [cand(1, 30000, D(2026, 9, 1), BETAMAQ), cand(2, 20000, D(2026, 9, 5), BETAMAQ),
                 cand(3, 45000, D(2026, 9, 10), BETAMAQ)])
        self.assertEqual((s.camada, s.faixa, s.alvo.aml_ids), (t.CAMADA_L5, t.FAIXA_AZUL, (1, 2)))
        self.assertTrue(any(e.codigo == "ordem_vencimento" for e in s.evidencias))

    def test_l5_orcamento_esgotado_devolve_chip_e_nada(self):
        """Budget exhausted, no other layer applies → no proposal + 'too many combinations'."""
        cands = [cand(100 + i, 1000 + 100 * i, D(2026, 9, 1), BETAMAQ) for i in range(20)]
        s = uma([linha(valor=12345, texto=TXT)], cands, config=cfg(comb_orcamento=50))
        self.assertEqual((s.acao, s.faixa), (t.ACAO_NENHUMA, t.FAIXA_NENHUMA))
        self.assertTrue(any("Too many combinations" in b for b in s.bloqueios), s.bloqueios)

    def test_l5_esgotado_com_l6_aplicavel_fica_laranja(self):
        cands = [cand(100 + i, 1000 + 100 * i, D(2026, 9, 1), BETAMAQ) for i in range(20)]
        cands += [cand(900, 12000, D(2026, 9, 2), BETAMAQ), cand(901, 13000, D(2026, 9, 3), BETAMAQ)]
        s = uma([linha(valor=12345, texto=TXT)], cands, config=cfg(comb_orcamento=50))
        self.assertEqual((s.faixa, s.camada), (t.FAIXA_LARANJA, t.CAMADA_L6))
        self.assertTrue(any("Too many combinations" in b for b in s.bloqueios))

    def test_l5_n1(self):
        a = linha(1, valor=30000, data=D(2026, 9, 14), texto=TXT)
        b = linha(2, valor=20000, texto=TXT)
        saida = sugerir([a, b], [cand(5340, 50000, D(2026, 9, 10), BETAMAQ)])
        self.assertEqual([s.alvo.linhas_irmas for s in saida], [(2,), (1,)])
        self.assertEqual([dict(s.alvo.valores) for s in saida], [{5340: 30000}, {5340: 20000}])
        self.assertTrue(all(s.faixa == t.FAIXA_AZUL for s in saida))

    def test_l5_n1_diario_diferente_nao_soma(self):
        a = linha(1, valor=30000, data=D(2026, 9, 14), texto=TXT)
        b = linha(2, valor=20000, texto=TXT, journal_id=11)
        saida = sugerir([a, b], [cand(5340, 50000, D(2026, 9, 10), BETAMAQ)])
        self.assertTrue(all(not s.alvo or not s.alvo.linhas_irmas for s in saida))
