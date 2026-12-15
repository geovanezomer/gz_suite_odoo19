# -*- coding: utf-8 -*-
"""Reforço semanal da memória de classificação.

**O buraco.** A memória aprende no `_post` da fatura. Mas a CORREÇÃO
feita depois de postada nunca era aprendida — e é justamente a decisão
mais confiável, porque alguém olhou e mudou.

Sem reforço, a memória guarda a primeira escolha e segue ensinando o
erro.
"""
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_memoria_reforco")
class TestMemoriaReforco(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Memoria = cls.env["gz.conta.memoria"]

    def test_cron_percorre_todas_as_empresas(self):
        """Um cron que só olha `env.company` deixa quatro para trás.

        Foi o mesmo defeito da sincronização de notas — e lá o operador
        via 'sincronizado' achando que as cinco tinham ido.
        """
        vistas = []

        def falso(self, meses=12, company=None, move_type="in_invoice"):
            vistas.append((company.id, move_type))
            return {"faturas_analisadas": 1, "aprendidas": 2}

        with patch.object(type(self.Memoria),
                          "gz_aprender_do_historico", falso):
            self.Memoria.gz_cron_reforcar()

        empresas = set(c.id for c in self.env["res.company"].search([]))
        self.assertEqual(set(e for e, _t in vistas), empresas)

    def test_cron_le_compra_e_venda(self):
        """Classificação de receita também se aprende."""
        tipos = []

        def falso(self, meses=12, company=None, move_type="in_invoice"):
            tipos.append(move_type)
            return {}

        with patch.object(type(self.Memoria),
                          "gz_aprender_do_historico", falso):
            self.Memoria.gz_cron_reforcar()

        self.assertIn("in_invoice", tipos)
        self.assertIn("out_invoice", tipos)

    def test_falha_numa_empresa_nao_derruba_as_outras(self):
        """Base com uma empresa mal configurada não pode travar o resto."""
        empresas = self.env["res.company"].search([])
        if len(empresas) < 2:
            self.skipTest("precisa de duas empresas")
        chamadas = []

        def falso(self, meses=12, company=None, move_type="in_invoice"):
            chamadas.append(company.id)
            if company.id == empresas[0].id:
                raise ValueError("empresa quebrada")
            return {"faturas_analisadas": 1, "aprendidas": 1}

        with patch.object(type(self.Memoria),
                          "gz_aprender_do_historico", falso):
            resultado = self.Memoria.gz_cron_reforcar()

        self.assertEqual(len(set(chamadas)), len(empresas),
                         "todas precisam ser TENTADAS")
        self.assertTrue(resultado["aprendidas"],
                        "as que funcionam precisam ter aprendido")

    def test_cron_esta_agendado(self):
        cron = self.env.ref("gz_mcp.cron_gz_memoria_reforcar",
                            raise_if_not_found=False)
        self.assertTrue(cron, "o cron precisa existir")
        self.assertTrue(cron.active, "nascer desativado é nunca rodar")
        self.assertEqual(cron.interval_type, "weeks")
        # `numbercall` não existe mais em ir.cron na v19 — foi o que
        # derrubou o upgrade na primeira tentativa. O teste falha se
        # alguém reintroduzir o campo copiando de documentação antiga.
        self.assertNotIn("numbercall", self.env["ir.cron"]._fields)

    def test_nao_reforca_memoria_de_conciliacao(self):
        """T18 (D-3): o cron não reforça mais `gz.conciliacao.memoria`.

        O reforço semanal contava a mesma linha a cada execução. O
        aprendizado de conciliação é do `gz_conciliacao`; aqui fica só a
        memória de classificação de faturas. (Substitui o antigo
        `test_reforca_tambem_a_memoria_de_conciliacao`, que exigia o
        comportamento defeituoso.)
        """
        if "gz.conciliacao.memoria" not in self.env:
            self.skipTest("modelo ausente")
        chamou = []

        def falso_conc(self, meses=12, company=None):
            chamou.append(company.id)
            return {}

        with patch.object(type(self.Memoria),
                          "gz_aprender_do_historico",
                          lambda *a, **k: {}):
            with patch.object(
                    type(self.env["gz.conciliacao.memoria"]),
                    "gz_aprender_do_historico", falso_conc):
                self.Memoria.gz_cron_reforcar()

        self.assertFalse(chamou, "o cron não pode mais reforçar a "
                                 "memória de conciliação (D-3)")
