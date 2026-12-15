# -*- coding: utf-8 -*-
"""Orçado vs realizado no fechamento e no painel.

O defeito de fundação que estes testes travam: o practical_amount do
base_account_budget devolve zero para linha sem conta analítica — e um
orçamento simples por posição, sem analítica, é como uma PME orça. Sem
o cálculo próprio, a comparação inteira diria "tudo dentro do orçado"
para sempre, que é pior do que não ter comparação: parece medido.
"""
from datetime import date, timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_orcamento")
class TestOrcadoRealizado(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Budget = cls.env.get("budget.budget")
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        if cls.Budget is None:
            return

        cls.conta_despesa = cls.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)
        cls.posicao = cls.env["account.budget.post"].create({
            "name": "Insumos Teste",
            "account_ids": [(6, 0, cls.conta_despesa.ids)],
        })
        # Orçamento anual de -12.000 (despesa), começando há 30 dias
        cls.orcamento = cls.Budget.create({
            "name": "Orçamento Teste",
            "date_from": cls.hoje - timedelta(days=30),
            "date_to": cls.hoje + timedelta(days=334),
            "budget_line": [(0, 0, {
                "general_budget_id": cls.posicao.id,
                "date_from": cls.hoje - timedelta(days=30),
                "date_to": cls.hoje + timedelta(days=334),
                "planned_amount": -12000.0,
            })],
        })
        cls.orcamento.action_budget_validate()
        cls.linha = cls.orcamento.budget_line

        cls.fechamento = cls.env["gz.fechamento.mes"].create({
            "mes": str(cls.hoje.month), "ano": cls.hoje.year,
            "company_id": cls.env.company.id,
        })

    def _skip(self):
        if self.Budget is None:
            self.skipTest("base_account_budget não instalado")

    def _lancar_despesa(self, valor, dias_atras=5):
        """Lança a despesa como entrada contábil, não como fatura.

        A primeira versão usava move_type='in_invoice' e a suíte
        derrubou: com l10n_latam_invoice_document instalado, fatura de
        FORNECEDOR exige número de documento — a nota vem de terceiro e
        o Odoo não pode numerá-la. Preencher o campo funcionaria, mas
        traria junto tipo de documento, sequência e validação de
        formato, tudo irrelevante para o que se testa aqui.

        O que o orçado vs realizado mede é account_move_line em conta de
        despesa. 'entry' produz exatamente isso, sem o aparato fiscal.
        """
        diario = self.env["account.journal"].search(
            [("type", "=", "general")], limit=1)
        contrapartida = self.env["account.account"].search(
            [("account_type", "=", "liability_payable")], limit=1)
        move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": diario.id,
            "date": self.hoje - timedelta(days=dias_atras),
            "line_ids": [
                (0, 0, {"name": "Insumo", "account_id": self.conta_despesa.id,
                        "debit": valor, "credit": 0.0}),
                (0, 0, {"name": "Contrapartida",
                        "account_id": contrapartida.id,
                        "debit": 0.0, "credit": valor}),
            ],
        })
        move.action_post()
        return move

    # ── O cálculo próprio, contra o defeito do terceiro ───────────────

    def test_realizado_sem_analitica_nao_e_zero(self):
        """O motivo de o cálculo existir: a linha não tem conta
        analítica, e mesmo assim o realizado tem de aparecer."""
        self._skip()
        self._lancar_despesa(500.0)
        realizado = self.fechamento._gz_realizado_linha(
            self.linha, self.hoje, self.env.company.id)
        self.assertLess(realizado, 0.0,
                        "despesa lançada e realizado zerado — o defeito "
                        "do practical_amount vazou para o nosso cálculo")
        self.assertAlmostEqual(abs(realizado), 500.0, places=2)
        # E o terceiro, de fato, devolve zero — se este assert quebrar,
        # eles corrigiram e podemos reavaliar o cálculo duplicado.
        self.assertEqual(self.linha.practical_amount, 0.0)

    def test_teorico_e_proporcional_ao_tempo(self):
        """31 dias decorridos de 365: o teórico é ~1/12 do planejado,
        não o planejado inteiro."""
        self._skip()
        teorico = self.fechamento._gz_teorico_linha(self.linha, self.hoje)
        proporcao = abs(teorico) / 12000.0
        self.assertGreater(proporcao, 0.05)
        self.assertLess(proporcao, 0.15,
                        "o teórico não está proporcional ao decorrido")

    # ── A verificação no fechamento ───────────────────────────────────

    def test_estouro_vira_item_do_checklist(self):
        self._skip()
        # gasto muito acima do teórico do primeiro mês (~1.000)
        self._lancar_despesa(5000.0)
        item = self.fechamento._gz_verificar_orcamento()
        self.assertTrue(item)
        self.assertEqual(item["codigo"], "orcamento")
        self.assertGreaterEqual(item["quantidade"], 1)
        self.assertFalse(item["bloqueante"],
                         "estouro é informação de decisão, não trava")
        self.assertIn("action", item)

    def test_dentro_do_orcado_informa_sem_alarmar(self):
        self._skip()
        self._lancar_despesa(200.0)  # bem abaixo do teórico
        item = self.fechamento._gz_verificar_orcamento()
        self.assertTrue(item)
        self.assertEqual(item["quantidade"], 0,
                         "gasto dentro do combinado não é desvio")

    def test_sem_orcamento_vigente_fica_mudo(self):
        """Verificação que dispara sempre vira ruído — sem orçamento no
        período, o item não existe."""
        self._skip()
        self.orcamento.action_budget_cancel()
        item = self.fechamento._gz_verificar_orcamento()
        self.assertIsNone(item)

    def test_checklist_completo_inclui_orcamento(self):
        """A integração de verdade: o item chega pelo super() do
        _gz_verificacoes, junto com as verificações que já existiam."""
        self._skip()
        codigos = [v["codigo"] for v in self.fechamento._gz_verificacoes()]
        self.assertIn("orcamento", codigos)
        self.assertIn("faturas_rascunho", codigos,
                      "as verificações originais têm de continuar")

    # ── O painel ──────────────────────────────────────────────────────

    def test_painel_traz_o_bloco(self):
        self._skip()
        self._lancar_despesa(800.0)
        dados = self.env["gz.painel.financeiro"].get_painel_data(meses=12)
        self.assertIn("orcamento", dados)
        self.assertTrue(dados["orcamento"], "há orçamento vigente")
        item = dados["orcamento"][0]
        for chave in ("posicao", "realizado", "teorico", "pct", "estourado"):
            self.assertIn(chave, item)

    def test_painel_sem_orcamento_devolve_lista_vazia(self):
        """A degradação que esconde o bloco no template."""
        self._skip()
        self.orcamento.action_budget_cancel()
        dados = self.env["gz.painel.financeiro"].get_painel_data(meses=12)
        self.assertEqual(dados["orcamento"], [])
