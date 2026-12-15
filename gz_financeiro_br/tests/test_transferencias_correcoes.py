# -*- coding: utf-8 -*-
"""Transferências — grupo C (09/10/2026).

Rodar: --test-tags gz_transferencias_correcoes
"""
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

DIA = date(2030, 4, 10)


@tagged("post_install", "-at_install", "gz_transferencias_correcoes")
class TestTransferenciasCorrecoes(TransactionCase):

    def setUp(self):
        super().setUp()
        self.emp = self.env.company
        self.banco = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", self.emp.id)], limit=1)
        if not (self.banco and self.emp.transfer_account_id):
            self.skipTest("Base sem banco ou sem conta de transferência.")
        self.emp.transfer_account_id.reconcile = True
        self.banco2 = self.env["account.journal"].create({
            "name": "Banco 2 2030", "code": "BK40", "type": "bank",
            "company_id": self.emp.id})

    # ── C25 ─────────────────────────────────────────────────────────
    def _interna(self):
        pagamento = self.env["account.payment"].create({
            "is_internal_transfer": True, "payment_type": "outbound",
            "partner_type": "supplier", "amount": 700.0, "date": DIA,
            "journal_id": self.banco.id,
            "destination_journal_id": self.banco2.id})
        pagamento.action_post()
        par = pagamento.paired_internal_transfer_payment_id
        self.assertTrue(par)
        return pagamento, par

    def test_c25_voltar_a_rascunho_leva_a_outra_perna(self):
        pagamento, par = self._interna()
        pagamento.action_draft()
        self.assertEqual(par.state, "draft")
        pagamento.action_post()
        self.assertNotEqual(par.state, "draft",
                            "confirmar de novo confirma a outra perna")

    def test_c25_cancelar_leva_a_outra_perna(self):
        pagamento, par = self._interna()
        par.action_cancel()
        self.assertEqual(pagamento.state, "canceled")
        self.assertEqual(par.state, "canceled")

    def test_c25_recusa_se_a_outra_perna_ja_casou_com_o_extrato(self):
        pagamento, par = self._interna()
        Pagamento = type(self.env["account.payment"])
        with patch.object(Pagamento, "_gz_casada_com_extrato",
                          staticmethod(lambda p: p == par)):
            with self.assertRaises(UserError):
                pagamento.action_cancel()
        self.assertNotEqual(pagamento.state, "canceled")

    # ── C26 / C27 ───────────────────────────────────────────────────
    def _irma(self):
        sem = {"no_vat_validation": True}
        self.emp.partner_id.with_context(**sem).vat = "29.979.661/0001-92"
        irma = self.env["res.company"].with_context(**sem).create({
            "name": "Filial C 2030", "vat": "29.979.661/0002-73",
            "currency_id": self.emp.currency_id.id})
        self.env.user.company_ids |= irma
        conta = self.env["account.account"].with_company(self.emp).create({
            "code": "1.01.01.12.00", "name": "Transferência de liquidez",
            "account_type": "asset_current", "reconcile": True})
        conta.with_company(irma).write({
            "code": "1.01.01.12.00", "company_ids": [(4, irma.id)]})
        # T15 (D-9): a perna de grupo fica aberta na conta de
        # transferências internas de cada empresa; a filial sem plano
        # de contas precisa de uma.
        irma.transfer_account_id = self.env["account.account"].with_company(
            irma).create({
                "code": "1.01.01.13.00", "name": "Transferências internas",
                "account_type": "asset_current", "reconcile": True,
                "company_ids": [(6, 0, irma.ids)]})
        banco_irma = self.env["account.journal"].with_company(irma).create({
            "name": "Banco filial 2030", "code": "BKF4", "type": "bank",
            "company_id": irma.id})
        return irma, banco_irma

    def _assistente_grupo(self, irma, diario=None):
        valores = {"modo": "grupo", "empresa_destino_id": irma.id,
                   "journal_origem_id": self.banco.id, "valor": 900.0,
                   "data": DIA}
        if diario:
            valores["journal_destino_id"] = diario.id
        return self.env["gz.transferencia"].create(valores)

    def test_c26_modo_grupo_salva_sem_diario_de_destino(self):
        irma, banco_irma = self._irma()
        assistente = self._assistente_grupo(irma)
        self.assertFalse(assistente.journal_destino_id)
        assistente = self._assistente_grupo(irma, banco_irma)
        self.assertEqual(assistente.journal_destino_id.company_id, irma,
                         "o diário de destino é da empresa de destino")

    def test_c26_diario_de_outra_empresa_e_recusado_no_modo_grupo(self):
        irma, _banco_irma = self._irma()
        with self.assertRaises(UserError):
            self._assistente_grupo(irma, self.banco2)

    def test_c27_estornar_uma_perna_estorna_a_outra(self):
        irma, banco_irma = self._irma()
        assistente = self._assistente_grupo(irma, banco_irma)
        acao = assistente.action_transferir()
        movs = self.env["account.move"].sudo().browse(
            acao["domain"][0][2])
        saida = movs.filtered(lambda m: m.company_id == self.emp)
        entrada = movs - saida
        self.assertEqual(saida.gz_transferencia_par_id, entrada)
        saida._reverse_moves(default_values_list=[{"date": DIA}],
                             cancel=True)
        self.assertTrue(entrada.reversal_move_ids,
                        "a perna da outra empresa foi estornada junto")
        self.assertEqual(entrada.reversal_move_ids.date, DIA)
