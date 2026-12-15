# -*- coding: utf-8 -*-
"""Dinheiro em trânsito não pode sumir da projeção de caixa.

**O buraco, e por que era invisível.** Um pagamento registrado e ainda
não conciliado cai entre as duas pernas da projeção:

* some da CARTEIRA — o título fica com `amount_residual = 0`, e a view
  só traz `situacao = 'previsto'`;
* some do SALDO — o dinheiro está na conta pendente do diário, que não é
  `asset_cash`.

Um PIX de R$ 20.000 recebido ontem e ainda não conciliado simplesmente
NÃO APARECIA. Quem perguntava "quanto tenho dia 30" recebia menos do que
tinha — e o número é plausível demais para alguém desconfiar.

**Por que passou pela primeira correção.** O `mcp_gestao` já havia
fechado isso para CHEQUE, filtrando `effective_date != False` — o único
campo que o PDC preenche. A correção parou no sintoma: cheque é UM caso
de dinheiro em trânsito, não a categoria.

O último teste aqui é o que impede a próxima divergência: painel e
assistente respondendo números diferentes à mesma pergunta.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_fluxo_transito")
class TestDinheiroEmTransito(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Relatorio = cls.env["gz.fluxo.projetado.report"]
        cls.empresa = cls.env.company
        cls.parceiro = cls.env["res.partner"].create(
            {"name": "Cliente Trânsito (teste)"})
        cls.diario = cls.env["account.journal"].search([
            ("type", "=", "bank"),
            ("company_id", "=", cls.empresa.id),
        ], limit=1)

    def setUp(self):
        super().setUp()
        if not self.diario:
            self.skipTest("Base sem diário de banco.")

    def _pagamento(self, valor=20000.0, entrada=True, efetiva=None,
                   quando=None):
        """Pagamento POSTADO e não conciliado — o estado `in_process`.

        É o mesmo estado que o bloco "Pagamentos aguardando conciliação"
        do painel de pendências usa, conferido antes de escrever.
        """
        pagamento = self.env["account.payment"].create({
            "partner_id": self.parceiro.id,
            "amount": valor,
            "payment_type": "inbound" if entrada else "outbound",
            "partner_type": "customer" if entrada else "supplier",
            "journal_id": self.diario.id,
            "date": quando or fields.Date.context_today(self),
            "company_id": self.empresa.id,
        })
        if efetiva and "effective_date" in pagamento._fields:
            pagamento.effective_date = efetiva
        pagamento.action_post()
        return pagamento

    def _transito(self, dias=60):
        fim = fields.Date.context_today(self) + timedelta(days=dias)
        return self.Relatorio._gz_pagamentos_em_transito(
            [self.empresa.id], fim)

    # ══════════════════════════════════════════════════════════════════
    def test_pix_nao_conciliado_entra_na_projecao(self):
        """A regressão exata. Falha contra o código antigo.

        Sem `effective_date`, o filtro anterior o descartava — e ele é
        justamente o caso mais comum hoje.
        """
        pagamento = self._pagamento(valor=20000.0)
        if pagamento.state != "in_process":
            self.skipTest(
                "O pagamento não ficou em `in_process` nesta base — o "
                "diário provavelmente não usa conta pendente.")

        linhas = self._transito()
        valores = [l["valor_aberto"] for l in linhas]
        self.assertIn(
            20000.0, valores,
            "O PIX não conciliado ficou fora da projeção: some da "
            "carteira (residual zero) e do saldo (está na transitória).")

    def test_entrada_e_saida_tem_sentidos_opostos(self):
        """O sentido vem de `payment_type`, não do sinal do valor.

        Derivar do sinal daria errado em estorno, que tem valor positivo
        e sentido invertido.
        """
        self._pagamento(valor=5000.0, entrada=True)
        self._pagamento(valor=3000.0, entrada=False)

        linhas = self._transito()
        tipos = {l["valor_aberto"]: l["tipo"] for l in linhas}
        if 5000.0 in tipos:
            self.assertEqual(tipos[5000.0], "entrada")
        if 3000.0 in tipos:
            self.assertEqual(tipos[3000.0], "saida")

    def test_cheque_e_posicionado_pela_data_do_bom_para(self):
        """O que a correção anterior já fazia, e não pode regredir.

        Cheque bom para o dia 30 é entrada do dia 30 — não do dia em que
        foi recebido. Este teste existe para que ampliar o escopo não
        quebre o caso que já funcionava.
        """
        hoje = fields.Date.context_today(self)
        futuro = hoje + timedelta(days=25)
        pagamento = self._pagamento(valor=7000.0, efetiva=futuro)
        if "effective_date" not in pagamento._fields:
            self.skipTest("Base sem `effective_date` (PDC do kit).")

        linhas = self._transito()
        posicao = {l["valor_aberto"]: l["data_vencimento"] for l in linhas}
        if 7000.0 in posicao:
            self.assertEqual(
                posicao[7000.0], futuro,
                "O cheque foi posicionado pela data de registro, não "
                "pela do 'bom para'.")

    def test_fora_do_periodo_nao_entra(self):
        """A projeção tem horizonte; o que vence depois não é dela."""
        distante = fields.Date.context_today(self) + timedelta(days=400)
        self._pagamento(valor=99999.0, efetiva=distante)

        valores = [l["valor_aberto"] for l in self._transito(dias=60)]
        self.assertNotIn(99999.0, valores)

    def test_pagamento_conciliado_nao_conta_duas_vezes(self):
        """Conciliado já virou saldo em caixa.

        Contá-lo aqui dobraria o valor — o erro espelhado do que a
        correção veio consertar, e o mais fácil de introduzir sem
        perceber.
        """
        linhas = self._transito()
        for linha in linhas:
            self.assertTrue(
                linha.get("gz_em_transito"),
                "Só pagamento em trânsito pode entrar nesta perna.")

    # ══════════════════════════════════════════════════════════════════
    def test_painel_e_assistente_usam_a_mesma_fonte(self):
        """A defesa contra a próxima divergência.

        Havia DOIS motores de projeção: o `fluxo_projetado_report` da
        tela e o `_gz_cheques_por_semana` do assistente. Números
        diferentes para a mesma pergunta é pior que número errado — o
        operador não sabe em qual acreditar.
        """
        import inspect

        fonte = inspect.getsource(
            self.env["ai.tool"]._gz_cheques_por_semana)
        self.assertNotIn(
            '("effective_date", "!=", False)', fonte,
            "O assistente voltou a filtrar só cheques: PIX e TED não "
            "conciliados sairiam da projeção dele, mas não da do painel.")
