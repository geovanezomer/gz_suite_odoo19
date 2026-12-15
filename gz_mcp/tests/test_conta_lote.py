# -*- coding: utf-8 -*-
"""Aplicar conta a todos os itens de uma vez.

**O caso que motivou.** Uma NF-e de material elétrico gerou 127 linhas
— 123 itens e 4 duplicatas. Todos os itens vão para a mesma conta, e
trocar uma a uma é inviável: o operador acaba aceitando o que veio.

E o que veio estava errado: a busca da conta transitória usava
`ilike 'outras despesas'` e casou com "Outras Despesas FINANCEIRAS".
Material elétrico foi para despesa financeira.
"""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_conta_lote")
class TestContaLote(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.parceiro = cls.env["res.partner"].create({"name": "Forn Lote"})
        cls.contas = cls.env["account.account"].search(
            [("account_type", "in", ("expense", "expense_direct_cost"))],
            limit=2)

    def _fatura(self, n_linhas=5):
        if len(self.contas) < 2:
            self.skipTest("precisa de duas contas de despesa")
        linhas = [(0, 0, {
            "name": "Item %s" % i,
            "quantity": 1,
            "price_unit": 10.0,
            "account_id": self.contas[0].id,
        }) for i in range(n_linhas)]
        return self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.parceiro.id,
            "invoice_line_ids": linhas,
        })

    def test_aplica_em_todas_as_linhas(self):
        fatura = self._fatura(5)
        wizard = self.env["gz.conta.lote.wizard"].create({
            "move_id": fatura.id,
            "account_id": self.contas[1].id,
        })
        wizard.action_aplicar()
        itens = fatura.invoice_line_ids.filtered(
            lambda l: l.display_type == "product")
        self.assertEqual(len(itens), 5)
        for linha in itens:
            self.assertEqual(linha.account_id, self.contas[1])

    def test_nao_toca_na_contrapartida(self):
        """**A regra que impede quebrar a partida dobrada.**

        Mudar a linha de fornecedor deixaria o lançamento
        desbalanceado — e o Odoo recusaria de qualquer forma, com erro
        que ninguém liga ao botão.
        """
        fatura = self._fatura(3)
        contrapartida = fatura.line_ids.filtered(
            lambda l: l.display_type != "product")
        antes = {l.id: l.account_id.id for l in contrapartida}
        wizard = self.env["gz.conta.lote.wizard"].create({
            "move_id": fatura.id,
            "account_id": self.contas[1].id,
        })
        wizard.action_aplicar()
        for linha in contrapartida:
            self.assertEqual(linha.account_id.id, antes[linha.id])

    def test_sugere_a_conta_da_maioria(self):
        """Em 120 de 123 linhas na mesma conta, a intenção é uniformizar.

        Sugerir a majoritária poupa procurá-la numa lista de 91 contas.
        """
        fatura = self._fatura(4)
        fatura.invoice_line_ids[0].account_id = self.contas[1]
        wizard = self.env["gz.conta.lote.wizard"].with_context(
            default_move_id=fatura.id).create({"move_id": fatura.id})
        valores = wizard.default_get(["account_id", "move_id"])
        # Três linhas na conta[0], uma na conta[1].
        self.assertEqual(valores.get("account_id"), self.contas[0].id)

    def test_fatura_lancada_e_recusada(self):
        """Mudar conta depois de postada exige estorno."""
        fatura = self._fatura(2)
        wizard = self.env["gz.conta.lote.wizard"].create({
            "move_id": fatura.id,
            "account_id": self.contas[1].id,
        })
        # Fatura de fornecedor postada exige número de documento
        # (l10n_latam) — sem ele o estado nem muda (26/09/2026).
        if "l10n_latam_document_number" in fatura._fields:
            fatura.l10n_latam_document_number = "999001"
        fatura.state = "posted"
        with self.assertRaises(UserError):
            wizard.action_aplicar()

    def test_registra_no_chatter(self):
        """Reclassificação em massa precisa deixar rastro."""
        fatura = self._fatura(3)
        antes = len(fatura.message_ids)
        self.env["gz.conta.lote.wizard"].create({
            "move_id": fatura.id,
            "account_id": self.contas[1].id,
        }).action_aplicar()
        self.assertGreater(len(fatura.message_ids), antes)


@tagged("post_install", "-at_install", "gz_conta_transitoria_fix")
class TestContaTransitoriaNaoFinanceira(TransactionCase):
    """A transitória não pode ser conta FINANCEIRA.

    `ilike 'outras despesas'` casou com "Outras Despesas Financeiras" e
    mandou material elétrico para lá. Busca por substring em nome de
    conta é armadilha: "despesas" aparece em metade do plano.
    """

    def test_transitoria_nao_e_financeira(self):
        move = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.env["res.partner"].create(
                {"name": "Forn Trans Fix"}).id,
        })
        conta = move._gz_conta_a_classificar()
        if not conta:
            self.skipTest("sem conta de despesa na empresa")
        nome = (conta.name or "").lower()
        for proibido in ("financeir", "deprecia", "juros"):
            self.assertNotIn(
                proibido, nome,
                "a conta transitória caiu em '%s' — material de "
                "manutenção iria para lá" % conta.name)
