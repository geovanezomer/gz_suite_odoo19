# -*- coding: utf-8 -*-
"""T15 — correção de causa do D-9 (transferência de grupo).

As pernas de `gz.transferencia` no modo grupo NÃO lançam mais na conta do
banco (`default_account_id` do diário). Em A: débito na conta de trânsito
entre estabelecimentos (1.01.01.12.00) e crédito na conta de
transferências internas de A (`res.company.transfer_account_id`); em B:
débito na de B e crédito na de trânsito. O banco é movimentado só pela
linha do extrato, que casa contra o item aberto na conta de
transferências da própria empresa.

Todos estes testes falham contra o código antigo (pernas no banco e
conciliação a partir da linha que corrompia o move do extrato).

Rodar: --test-tags /gz_financeiro_br:TestTransferenciaGrupoD9
"""
from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

DIA = date(2031, 6, 10)
VALOR = 900.0
SEM_VAT = {"no_vat_validation": True}


@tagged("post_install", "-at_install", "gz_transferencia_d9")
class TestTransferenciaGrupoD9(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # FOR = empresa atual; MFU = mesma raiz de CNPJ (estabelecimento);
        # ICA = outra raiz (pessoa jurídica diferente).
        cls.for_ = cls.env.company
        cls.banco_for = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.for_.id)],
            limit=1)
        assert cls.banco_for and cls.banco_for.suspense_account_id, (
            "setup: FOR sem banco com transitória")
        cls.for_.partner_id.with_context(**SEM_VAT).vat = "29.979.661/0001-92"

        cls.mfu = cls.env["res.company"].with_context(**SEM_VAT).create({
            "name": "GZC T15 MFU", "vat": "29.979.661/0002-73",
            "currency_id": cls.for_.currency_id.id,
            "country_id": cls.for_.country_id.id})
        cls.ica = cls.env["res.company"].with_context(**SEM_VAT).create({
            "name": "GZC T15 ICA", "vat": "11.444.777/0001-61",
            "currency_id": cls.for_.currency_id.id,
            "country_id": cls.for_.country_id.id})
        cls.env.user.company_ids |= cls.mfu | cls.ica
        cls.env["account.chart.template"].try_loading(
            "generic_coa", company=cls.mfu, install_demo=False)
        cls.banco_mfu = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.mfu.id)],
            limit=1)
        assert cls.banco_mfu, "setup: MFU sem banco"

        # Conta de trânsito entre estabelecimentos, compartilhada.
        Conta = cls.env["account.account"]
        cls.transito = Conta.with_company(cls.for_).search([
            ("code", "=", "1.01.01.12.00"),
            ("company_ids", "in", [cls.for_.id])], limit=1)
        if not cls.transito:
            cls.transito = Conta.with_company(cls.for_).create({
                "code": "1.01.01.12.00",
                "name": "Transferência de liquidez",
                "account_type": "asset_current", "reconcile": True})
        cls.transito.with_company(cls.mfu).write({
            "code": "1.01.01.12.00", "company_ids": [(4, cls.mfu.id)]})

        # Conta de transferências internas de cada empresa (nativa).
        for emp in (cls.for_, cls.mfu):
            if not emp.transfer_account_id:
                emp.transfer_account_id = Conta.with_company(emp).create({
                    "code": "1.01.99.%s" % emp.id,
                    "name": "Transferências internas T15",
                    "account_type": "asset_current", "reconcile": True,
                    "company_ids": [(6, 0, emp.ids)]})
            emp.transfer_account_id.reconcile = True
        cls.transf_for = cls.for_.transfer_account_id
        cls.transf_mfu = cls.mfu.transfer_account_id

    # ------------------------------------------------------------------
    def _transferir(self, linha=None, destino=None, diario=None):
        Assistente = self.env["gz.transferencia"]
        if linha:
            Assistente = Assistente.with_context(gz_linha_extrato_id=linha.id)
        destino = destino or self.mfu
        valores = {
            "modo": "grupo", "empresa_destino_id": destino.id,
            "journal_origem_id": self.banco_for.id,
            "valor": VALOR, "data": DIA}
        diario = self.banco_mfu if diario is None else diario
        if diario:
            valores["journal_destino_id"] = diario.id
        acao = Assistente.create(valores).action_transferir()
        pernas = self.env["account.move"].sudo().browse(acao["domain"][0][2])
        saida = pernas.filtered(lambda m: m.company_id == self.for_)
        entrada = pernas - saida
        self.assertEqual((len(saida), len(entrada)), (1, 1))
        return saida, entrada

    def _linha(self, empresa, diario, valor, texto):
        linha = self.env["account.bank.statement.line"].with_company(
            empresa).create({"journal_id": diario.id, "date": DIA,
                             "amount": valor, "payment_ref": texto})
        self.assertFalse(linha.is_reconciled)
        return linha

    @staticmethod
    def _foto(move):
        """Estado do move do extrato: state + linhas (id, conta, saldo)."""
        return (move.state, sorted(
            (l.id, l.account_id.id, round(l.balance, 2), l.reconciled)
            for l in move.line_ids))

    @staticmethod
    def _contas(move):
        return sorted(
            (l.account_id.id, round(l.debit, 2), round(l.credit, 2))
            for l in move.line_ids)

    def _conciliar_com_aberto(self, linha, conta):
        """O que o motor novo faz em L1: troca a transitória da linha pela
        conta de transferências e concilia com o item aberto do wizard."""
        _liq, suspensa, _outras = linha._seek_for_lines()
        aberto = self.env["account.move.line"].sudo().search([
            ("account_id", "=", conta.id),
            ("company_id", "=", linha.company_id.id),
            ("reconciled", "=", False), ("parent_state", "=", "posted"),
            ("amount_residual", "=", linha.amount)])
        self.assertEqual(len(aberto), 1, "um item aberto para casar")
        linha.move_id.with_context(skip_readonly_check=True).write({
            "line_ids": [Command.update(suspensa.id, {"account_id": conta.id})]})
        (suspensa | aberto).reconcile()
        linha.invalidate_recordset(["is_reconciled", "amount_residual"])

    def _saldo(self, conta, empresa, moves=None):
        dominio = [("account_id", "=", conta.id),
                   ("company_id", "=", empresa.id),
                   ("parent_state", "=", "posted")]
        if moves is not None:
            dominio.append(("move_id", "in", moves.ids))
        linhas = self.env["account.move.line"].sudo().search(dominio)
        return round(sum(linhas.mapped("balance")), 2)

    # ------------------------------------------------------------------
    def test_pernas_nas_contas_certas_e_banco_nao_movimentado(self):
        saida, entrada = self._transferir()
        self.assertEqual((saida.state, entrada.state), ("posted", "posted"))
        self.assertEqual(self._contas(saida), sorted([
            (self.transito.id, VALOR, 0.0), (self.transf_for.id, 0.0, VALOR)]),
            "A: D trânsito / C transferências internas de A")
        self.assertEqual(self._contas(entrada), sorted([
            (self.transf_mfu.id, VALOR, 0.0), (self.transito.id, 0.0, VALOR)]),
            "B: D transferências internas de B / C trânsito")
        # Banco movimentado 0× pelo wizard, nas duas empresas.
        pernas = saida | entrada
        self.assertFalse(pernas.line_ids.filtered(
            lambda l: l.account_id in (self.banco_for.default_account_id
                                       | self.banco_mfu.default_account_id)))
        self.assertEqual(self._saldo(self.banco_for.default_account_id,
                                     self.for_, pernas), 0.0)
        self.assertEqual(self._saldo(self.banco_mfu.default_account_id,
                                     self.mfu, pernas), 0.0)
        # Trânsito compartilhada se anula no consolidado.
        self.assertEqual(
            self._saldo(self.transito, self.for_, pernas)
            + self._saldo(self.transito, self.mfu, pernas), 0.0)

    def test_item_aberto_na_conta_de_transferencias_de_cada_empresa(self):
        saida, entrada = self._transferir()
        aberto_a = saida.line_ids.filtered(
            lambda l: l.account_id == self.transf_for)
        aberto_b = entrada.line_ids.filtered(
            lambda l: l.account_id == self.transf_mfu)
        self.assertEqual(
            (round(aberto_a.amount_residual, 2), aberto_a.reconciled),
            (-VALOR, False), "A: crédito de 900 aberto em transferências")
        self.assertEqual(
            (round(aberto_b.amount_residual, 2), aberto_b.reconciled),
            (VALOR, False), "B: débito de 900 aberto em transferências")
        self.assertEqual(aberto_a.company_id, self.for_)
        self.assertEqual(aberto_b.company_id, self.mfu)

    def test_extratos_casam_e_banco_movimentado_uma_vez(self):
        """FOR→MFU: cada linha casa com o item aberto da própria empresa;
        banco movimentado 1× em cada uma; transferências zeradas."""
        saida, entrada = self._transferir()
        linha_a = self._linha(self.for_, self.banco_for, -VALOR,
                              "PIX ENVIADO GZC T15 MFU")
        linha_b = self._linha(self.mfu, self.banco_mfu, VALOR,
                              "PIX RECEBIDO GZC T15 FOR")
        self._conciliar_com_aberto(linha_a, self.transf_for)
        self._conciliar_com_aberto(linha_b.with_company(self.mfu),
                                   self.transf_mfu)
        self.assertTrue(linha_a.is_reconciled)
        self.assertTrue(linha_b.is_reconciled)
        moves_a = saida | linha_a.move_id
        moves_b = entrada | linha_b.move_id
        self.assertEqual(self._saldo(self.banco_for.default_account_id,
                                     self.for_, moves_a), -VALOR)
        self.assertEqual(self._saldo(self.banco_mfu.default_account_id,
                                     self.mfu, moves_b), VALOR)
        self.assertEqual(self._saldo(self.transf_for, self.for_, moves_a), 0.0)
        self.assertEqual(self._saldo(self.transf_mfu, self.mfu, moves_b), 0.0)
        self.assertEqual(linha_a.move_id.state, "posted")
        self.assertEqual(linha_b.move_id.state, "posted")

    def test_a_partir_da_linha_nao_altera_o_move_do_extrato(self):
        linha = self._linha(self.for_, self.banco_for, -VALOR,
                            "PIX ENVIADO GZC T15 MFU")
        antes = self._foto(linha.move_id)
        saida, entrada = self._transferir(linha=linha)
        linha.move_id.invalidate_recordset()
        linha.invalidate_recordset()
        self.assertEqual(self._foto(linha.move_id), antes,
                         "o wizard nunca altera o move do extrato")
        self.assertFalse(linha.is_reconciled,
                         "a conciliação é da tela, não do wizard")
        self.assertEqual(self._saldo(self.banco_for.default_account_id,
                                     self.for_, saida | linha.move_id), -VALOR)
        # E a linha continua conciliável contra o item aberto.
        self._conciliar_com_aberto(linha, self.transf_for)
        self.assertTrue(linha.is_reconciled)

    def test_sem_diario_de_destino_usa_banco_e_nao_toca_nele(self):
        _saida, entrada = self._transferir(diario=False)
        self.assertEqual(entrada.journal_id.type, "bank")
        self.assertFalse(entrada.line_ids.filtered(
            lambda l: l.account_id == entrada.journal_id.default_account_id))

    def test_sem_conta_de_transferencias_erro_acionavel_e_nada_criado(self):
        Move = self.env["account.move"].sudo()
        ref = "Transferência %s → %s" % (self.for_.name, self.mfu.name)
        self.mfu.transfer_account_id = False
        with self.assertRaises(UserError) as erro:
            self._transferir()
        self.assertIn(self.mfu.name, str(erro.exception))
        self.assertIn("Configurações › Contabilidade", str(erro.exception))
        self.assertFalse(Move.search([("ref", "=", ref)]),
                         "nenhuma perna criada pela metade")

    def test_conta_de_transferencias_sem_conciliacao_e_recusada(self):
        self.for_.transfer_account_id = self.env["account.account"].with_company(
            self.for_).create({
                "code": "1.01.98.%s" % self.for_.id,
                "name": "Transferências sem conciliação T15",
                "account_type": "asset_current", "reconcile": False})
        with self.assertRaises(UserError) as erro:
            self._transferir()
        self.assertIn(self.for_.name, str(erro.exception))

    def test_outra_raiz_de_cnpj_continua_recusada(self):
        """FOR→ICA é mútuo, não transferência: recusado, nada lançado."""
        Move = self.env["account.move"].sudo()
        antes = Move.search_count([("company_id", "=", self.ica.id)])
        with self.assertRaises(UserError):
            self._transferir(destino=self.ica, diario=False)
        self.assertEqual(
            Move.search_count([("company_id", "=", self.ica.id)]), antes)
