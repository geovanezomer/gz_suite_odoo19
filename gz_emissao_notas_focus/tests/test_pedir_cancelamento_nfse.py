# -*- coding: utf-8 -*-
"""Decisão 8 do dono (15/12/2026, obra ARQ F3 etapa 3c): o lançamento de uma fatura com NFS-e foi
estornado por outro módulo (a multa da saída desfeita, no `gz_clinica`). A nota continua valendo
na prefeitura e este módulo é o dono dela: vira uma ATIVIDADE para o financeiro cancelar a NFS-e,
e nada é cancelado automaticamente. Falha no `d3457f8`: o método não existia."""
from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_f3_c3c")
class TestPedirCancelamentoNfse(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Move = cls.env["account.move"]
        cls.cliente = cls.env["res.partner"].create({"name": "Tomador 3c", "vat": "52998224725"})
        cls.produto = cls.env["product.product"].create({
            "name": "Multa 3c", "type": "service", "list_price": 60.0})

    def _fatura(self, estado_fiscal):
        move = self.Move.create({
            "move_type": "out_invoice", "partner_id": self.cliente.id,
            "invoice_date": fields.Date.context_today(self.Move),
            "invoice_line_ids": [(0, 0, {"product_id": self.produto.id, "quantity": 1,
                                         "price_unit": 60.0})]})
        move.action_post()
        if estado_fiscal != "not_sent":
            move.write({"l10n_br_fiscal_state": estado_fiscal, "l10n_br_fiscal_ref": "REF-3C",
                        "l10n_br_fiscal_number": "321"})
        return move

    def _atividades(self, move):
        return self.env["mail.activity"].search([
            ("res_model", "=", "account.move"), ("res_id", "=", move.id),
            ("summary", "like", "Cancelar a NFS-e")])

    def test_nota_autorizada_vira_tarefa_e_nao_e_cancelada(self):
        move = self._fatura("authorized")
        move._gz_pedir_cancelamento_nfse("multa da saída desfeita: teste")
        atividade = self._atividades(move)
        self.assertEqual(len(atividade), 1, "o financeiro recebe a tarefa")
        self.assertIn("321", str(atividade.note), "a tarefa diz qual nota cancelar")
        self.assertIn("multa da saída desfeita", str(atividade.note))
        self.assertEqual(move.l10n_br_fiscal_state, "authorized",
                         "nada é cancelado automaticamente")
        move._gz_pedir_cancelamento_nfse("de novo")
        self.assertEqual(len(self._atividades(move)), 1, "a tarefa não empilha")

    def test_nota_em_emissao_pede_para_consultar(self):
        move = self._fatura("pending")
        move._gz_pedir_cancelamento_nfse("teste")
        self.assertIn("em emissão", str(self._atividades(move).note))

    def test_sem_nota_nao_cria_tarefa(self):
        for estado in ("not_sent", "cancelled", "error"):
            with self.subTest(estado=estado):
                move = self._fatura(estado)
                self.assertFalse(move._gz_pedir_cancelamento_nfse("teste"))
                self.assertFalse(self._atividades(move))
