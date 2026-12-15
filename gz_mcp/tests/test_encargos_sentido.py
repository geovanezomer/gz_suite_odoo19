# -*- coding: utf-8 -*-
"""O SENTIDO do lançamento de encargos, nos dois lados.

**Por que este arquivo existe.** O portfólio já tinha testes de encargo —
`test_titulo_baixar.py:235` e `:253` — e os dois usam `in_invoice`. O único
teste de recebível (`:358`) conferia qual CONTA foi usada e o
`payment_type`, nunca o débito e o crédito.

Com isso, `_gz_lancar_encargos` decidia o sentido por `encargos > 0` para
os dois lados. Juros de R$ 15 recebidos de um cliente CREDITAVAM o banco —
o dinheiro que entrou saía dos livros, e a receita financeira virava
despesa. O banco errava por duas vezes o valor do encargo, sem sintoma
nenhum em tela.

Testar "qual conta" e não "qual sentido" é o que deixou isso passar. Aqui
os quatro casos são exercidos pelo débito e pelo crédito, que é o que a
contabilidade realmente afirma.
"""
from odoo.tests import tagged

from .test_titulo_baixar import TestTituloBaixar


@tagged("post_install", "-at_install", "gz_encargos_sentido")
class TestEncargosSentido(TestTituloBaixar):
    """Reaproveita o cenário de `test_titulo_baixar`.

    Herdar em vez de copiar o `setUpClass`: cópia de helper foi o que
    produziu 47 `AttributeError` numa sessão anterior desta base, e o
    cenário aqui é exatamente o mesmo — parceiro, diário e contas.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Conta PRÓPRIA de receita financeira. A base traz
        # `conta_despesa_fin` e `conta_desc_incond`; nenhuma das duas é de
        # receita, e usar uma de despesa aqui esconderia justamente o que
        # o teste quer afirmar sobre o lado do recebível.
        cls.conta_receita_fin = cls.env["account.account"].create({
            "name": "Receitas Financeiras (teste)",
            "code": "TSTRECFIN",
            "account_type": "income_other",
            # `company_ids` (Many2many) e não `company_id`: é como a
            # classe base cria as contas dela, conferido antes de
            # escrever.
            "company_ids": [(6, 0, [cls.company.id])],
        })

    def _linhas_do_encargo(self, resultado):
        """(linha do banco, linha de resultado) do lançamento de encargos."""
        lancamento = self.env["account.move"].browse(
            resultado["encargos"]["lancamento_id"]["move_id"])
        self.assertTrue(lancamento.exists(),
                        "O lançamento de encargos deveria existir.")
        banco = lancamento.line_ids.filtered(
            lambda l: l.account_id == self.diario_banco.default_account_id)
        resultado_ = lancamento.line_ids - banco
        self.assertEqual(len(banco), 1, "Uma linha de banco, exatamente.")
        self.assertEqual(len(resultado_), 1, "Uma linha de resultado.")
        return banco, resultado_

    # ══════════════════════════════════════════════════════════════════
    # RECEBÍVEL — o lado que estava invertido
    # ══════════════════════════════════════════════════════════════════
    def _test_juros_recebido_debita_o_banco_corpo(self):
        """Cliente pagou juros: entrou MAIS dinheiro, e isso é receita.

        Era o caso quebrado. O código creditava o banco em 15 — o mesmo
        que registrar uma saída —, então o saldo ficava R$ 30 abaixo do
        real: os 15 que entraram e não foram lançados, mais 15 lançados
        ao contrário.
        """
        self._configurar_conta_encargos(self.conta_receita_fin, pagar=False)
        move = self._fatura(tipo="out_invoice", valor=600.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           juros=15.0)

        banco, resultado = self._linhas_do_encargo(res)
        self.assertAlmostEqual(
            banco.debit, 15.0, places=2,
            msg="Juros RECEBIDO entra no banco: debita.")
        self.assertAlmostEqual(banco.credit, 0.0, places=2)
        self.assertAlmostEqual(
            resultado.credit, 15.0, places=2,
            msg="A contrapartida é receita financeira: credita.")

    def _test_desconto_concedido_credita_o_banco_corpo(self):
        """Desconto ao cliente: entrou MENOS dinheiro, e isso é despesa."""
        self._configurar_conta_encargos(self.conta_receita_fin, pagar=False)
        move = self._fatura(tipo="out_invoice", valor=600.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           desconto=20.0)

        banco, resultado = self._linhas_do_encargo(res)
        self.assertAlmostEqual(
            banco.credit, 20.0, places=2,
            msg="Desconto CONCEDIDO sai do banco: credita.")
        self.assertAlmostEqual(
            resultado.debit, 20.0, places=2,
            msg="A contrapartida é despesa: debita.")

    # ══════════════════════════════════════════════════════════════════
    # PAGÁVEL — o lado que já estava certo. Fica aqui para que a
    # correção do recebível não o quebre em troca.
    # ══════════════════════════════════════════════════════════════════
    def _test_juros_pago_credita_o_banco_corpo(self):
        self._configurar_conta_encargos(self.conta_despesa_fin)
        move = self._fatura(tipo="in_invoice", valor=1000.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           juros=30.0)

        banco, resultado = self._linhas_do_encargo(res)
        self.assertAlmostEqual(
            banco.credit, 30.0, places=2,
            msg="Juros PAGO sai do banco: credita.")
        self.assertAlmostEqual(
            resultado.debit, 30.0, places=2,
            msg="A contrapartida é despesa financeira: debita.")

    def _test_desconto_obtido_debita_o_banco_corpo(self):
        self._configurar_conta_encargos(self.conta_despesa_fin)
        move = self._fatura(tipo="in_invoice", valor=1000.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           desconto=40.0)

        banco, resultado = self._linhas_do_encargo(res)
        self.assertAlmostEqual(
            banco.debit, 40.0, places=2,
            msg="Desconto OBTIDO fica no banco: debita.")
        self.assertAlmostEqual(
            resultado.credit, 40.0, places=2,
            msg="A contrapartida é receita: credita.")

    # ══════════════════════════════════════════════════════════════════
    # A partida dobrada fecha nos quatro casos — a verificação que
    # pegaria qualquer inversão futura, independentemente do sinal.
    # ══════════════════════════════════════════════════════════════════
    def _test_partida_dobrada_fecha_nos_quatro_casos_corpo(self):
        casos = [
            ("out_invoice", {"juros": 15.0}),
            ("out_invoice", {"desconto": 20.0}),
            ("in_invoice", {"juros": 30.0}),
            ("in_invoice", {"desconto": 40.0}),
        ]
        for tipo, encargo in casos:
            with self.subTest(tipo=tipo, encargo=encargo):
                self._configurar_conta_encargos(
                    self.conta_despesa_fin if tipo == "in_invoice"
                    else self.conta_receita_fin,
                    pagar=(tipo == "in_invoice"))
                move = self._fatura(tipo=tipo, valor=600.0)
                res = self._baixar(move_id=move.id,
                                   journal_id=self.diario_banco.id,
                                   **encargo)
                banco, resultado = self._linhas_do_encargo(res)
                self.assertAlmostEqual(
                    banco.debit + resultado.debit,
                    banco.credit + resultado.credit, places=2,
                    msg="Débito e crédito precisam fechar.")

    def test_juros_recebido_debita_o_banco(self):
        with self._sem_nativo():
            self._test_juros_recebido_debita_o_banco_corpo()

    def test_desconto_concedido_credita_o_banco(self):
        with self._sem_nativo():
            self._test_desconto_concedido_credita_o_banco_corpo()

    def test_juros_pago_credita_o_banco(self):
        with self._sem_nativo():
            self._test_juros_pago_credita_o_banco_corpo()

    def test_desconto_obtido_debita_o_banco(self):
        with self._sem_nativo():
            self._test_desconto_obtido_debita_o_banco_corpo()

    def test_partida_dobrada_fecha_nos_quatro_casos(self):
        with self._sem_nativo():
            self._test_partida_dobrada_fecha_nos_quatro_casos_corpo()

