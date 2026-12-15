# -*- coding: utf-8 -*-
"""T0.2 — Prova do vermelho: D-9, transferência de grupo com dupla contagem.

`gz.transferencia` no modo grupo lança as pernas na conta padrão do
diário (`default_account_id`) e a linha do extrato, que já movimenta o
banco, tenta casar com essa perna. Resultado: o banco é movimentado duas
vezes e a linha do extrato fica pendente (o erro é engolido).

O teste afirma o comportamento CORRETO e falha no código atual. Fora da
suíte padrão. Rodar: --test-tags gzc_prova
"""
from datetime import date

from odoo import Command
from odoo.tests import TransactionCase, tagged

DIA = date(2031, 5, 20)
SEM_VAT = {"no_vat_validation": True}


@tagged("-standard", "gzc_prova", "post_install", "-at_install")
class TestProvaTransferenciaGrupo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "ai.tool" not in cls.env:
            return
        cls.emp = cls.env.company
        cls.banco = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.emp.id)], limit=1)
        assert cls.banco and cls.banco.suspense_account_id, (
            "setup: empresa sem banco com transitória")
        cls.banco.suspense_account_id.reconcile = True

        # Duas empresas da MESMA raiz de CNPJ (estabelecimentos).
        cls.emp.partner_id.with_context(**SEM_VAT).vat = "29.979.661/0001-92"
        cls.irma = cls.env["res.company"].with_context(**SEM_VAT).create({
            "name": "GZC Prova Filial", "vat": "29.979.661/0002-73",
            "currency_id": cls.emp.currency_id.id,
            "country_id": cls.emp.country_id.id})
        cls.env.user.company_ids |= cls.irma
        cls.env["account.chart.template"].try_loading(
            "generic_coa", company=cls.irma, install_demo=False)
        conta = cls.env["account.account"].with_company(cls.emp).create({
            "code": "1.01.01.12.00", "name": "Transferência de liquidez",
            "account_type": "asset_current", "reconcile": True})
        conta.with_company(cls.irma).write({
            "code": "1.01.01.12.00", "company_ids": [(4, cls.irma.id)]})
        cls.banco_irma = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.irma.id)],
            limit=1)
        assert cls.banco_irma, "setup: filial sem banco"

    def setUp(self):
        super().setUp()
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado: sem motor de conciliação.")

    def _transferir(self, linha=None):
        Assistente = self.env["gz.transferencia"]
        if linha:
            Assistente = Assistente.with_context(gz_linha_extrato_id=linha.id)
        assistente = Assistente.create({
            "modo": "grupo", "empresa_destino_id": self.irma.id,
            "journal_origem_id": self.banco.id,
            "journal_destino_id": self.banco_irma.id,
            "valor": 900.0, "data": DIA})
        acao = assistente.action_transferir()
        pernas = self.env["account.move"].sudo().browse(acao["domain"][0][2])
        self.assertEqual(len(pernas), 2, "setup: duas pernas criadas")
        return pernas

    def _linha(self):
        linha = self.env["account.bank.statement.line"].create({
            "journal_id": self.banco.id, "date": DIA, "amount": -900.0,
            "payment_ref": "PIX ENVIADO GZC PROVA FILIAL"})
        self.assertFalse(linha.is_reconciled)
        return linha

    def _movimento_banco(self, moves):
        conta_banco = self.banco.default_account_id
        linhas = self.env["account.move.line"].sudo().search([
            ("account_id", "=", conta_banco.id),
            ("company_id", "=", self.emp.id),
            ("parent_state", "=", "posted"),
            ("move_id", "in", moves.ids)])
        return round(sum(linhas.mapped("balance")), 2), linhas

    def test_d9_transferencia_antes_do_extrato_banco_uma_vez(self):
        """Transfere pelo menu; o extrato da saída chega depois."""
        pernas = self._transferir()
        linha = self._linha()

        total, linhas = self._movimento_banco(pernas | linha.move_id)
        self.assertEqual(
            total, -900.0,
            "D-9: banco %s movimentado %s pela transferência + extrato "
            "(esperado -900,00, uma vez) em %s" % (
                self.banco.default_account_id.code, total,
                sorted(set(linhas.mapped("move_id.name")))))

        # Linha conciliável: a perna de A deixa um item aberto (crédito
        # de 900) fora da conta do banco, contra o qual a linha casa.
        saida = pernas.filtered(lambda m: m.company_id == self.emp)
        abertos = saida.line_ids.filtered(
            lambda l: l.account_id != self.banco.default_account_id
            and l.account_id.reconcile and not l.reconciled
            and round(l.amount_residual, 2) == -900.0)
        self.assertTrue(
            abertos,
            "D-9: a perna de saída não deixa item aberto para a linha do "
            "extrato casar (linhas: %s)" % [
                (l.account_id.code, l.debit, l.credit)
                for l in saida.line_ids])

    def test_d9_transferencia_a_partir_da_linha_concilia_sem_segunda_liquidez(self):
        """Transfere a partir da linha do extrato (fila → Transferir)."""
        linha = self._linha()
        move_extrato = linha.move_id
        pernas = self._transferir(linha)

        conta_banco = self.banco.default_account_id
        no_banco = move_extrato.line_ids.filtered(
            lambda l: l.account_id == conta_banco)
        self.assertEqual(
            (move_extrato.state, len(no_banco)), ("posted", 1),
            "D-9: move do extrato ficou %s com %s linha(s) na conta do "
            "banco (esperado posted com 1)" % (
                move_extrato.state, len(no_banco)))

        total, linhas = self._movimento_banco(pernas | move_extrato)
        self.assertEqual(
            total, -900.0,
            "D-9: banco movimentado %s (esperado -900,00) em %s" % (
                total, sorted(set(linhas.mapped("move_id.name")))))

        # T15: o wizard NUNCA altera o move do extrato (V5); a conciliação
        # é da tela. O aceite é "linha conciliável": há um item aberto
        # único de −900 na conta de transferências da empresa, e casar a
        # linha com ele (o que o motor faz em L1) a concilia sem segunda
        # linha de liquidez.
        linha.invalidate_recordset(["is_reconciled"])
        self.assertFalse(linha.is_reconciled,
                         "D-9: o wizard não concilia (nem toca) a linha")
        conta = self.emp.transfer_account_id
        aberto = pernas.line_ids.filtered(
            lambda l: l.account_id == conta and not l.reconciled
            and round(l.amount_residual, 2) == -900.0)
        self.assertEqual(len(aberto), 1,
                         "D-9: sem item aberto para a linha casar")
        _liq, suspensa, _outras = linha._seek_for_lines()
        move_extrato.with_context(skip_readonly_check=True).write({
            "line_ids": [Command.update(suspensa.id,
                                        {"account_id": conta.id})]})
        (suspensa | aberto).reconcile()
        linha.invalidate_recordset(["is_reconciled"])
        self.assertTrue(
            linha.is_reconciled,
            "D-9: linha do extrato não ficou conciliável")
        self.assertEqual(
            (move_extrato.state, self._movimento_banco(
                pernas | move_extrato)[0]), ("posted", -900.0))
