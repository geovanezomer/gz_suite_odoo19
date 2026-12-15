# -*- coding: utf-8 -*-
"""NFS-e "ao receber" reconfere o pagamento antes de emitir (FIN-8, avaliação de 11/11/2026).

O pagamento só MARCA a fatura e a rotina de 5 minutos emite depois — justamente para não sair nota de
pagamento desfeito. Mas desfazer o pagamento depois da marca não a apagava: a rotina filtrava só a
marca e `state = posted` e emitia a nota de um atendimento cujo recebimento foi cancelado (vira
cancelamento fiscal). Nenhuma chamada sai para a Focus: `gz_emitir_nota` é substituída.
"""
from unittest.mock import patch

from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "gz_nfse_ao_receber")
class TestNfseAoReceber(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_nfse_ao_receber = True
        cls.cliente = cls.env["res.partner"].create({"name": "Paciente NFS-e ao receber"})
        cls.banco = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.empresa.id)], limit=1)

    def _fatura(self):
        fatura = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": self.cliente.id,
            "invoice_line_ids": [(0, 0, {"name": "Consulta", "quantity": 1, "price_unit": 100.0,
                                         "tax_ids": [(5, 0, 0)]})]})
        fatura.action_post()
        return fatura

    def _pagar(self, fatura):
        return self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=fatura.ids,
        ).create({"journal_id": self.banco.id})._create_payments()

    def _rodar(self):
        emitidas = []
        Move = type(self.env["account.move"])
        with patch.object(Move, "gz_emitir_nota", lambda fatura, *a, **k: emitidas.append(fatura.id)):
            self.env["account.move"]._cron_gz_nfse_ao_receber()
        return emitidas

    def test_paga_emite(self):
        fatura = self._fatura()
        self._pagar(fatura)
        self.assertTrue(fatura.gz_nfse_automatica_pendente, "pagar marca")
        self.assertEqual(self._rodar(), [fatura.id])
        self.assertFalse(fatura.gz_nfse_automatica_pendente)

    def test_pagamento_desfeito_antes_da_rotina_nao_emite(self):
        """FIN-8: pagou (marcou), o pagamento foi cancelado nos 5 minutos — a rotina não emite e
        tira a marca."""
        fatura = self._fatura()
        pagamento = self._pagar(fatura)
        self.assertTrue(fatura.gz_nfse_automatica_pendente)
        pagamento.action_draft()
        pagamento.action_cancel()
        self.assertEqual(fatura.payment_state, "not_paid")
        self.assertEqual(self._rodar(), [], "nota de recebimento desfeito não sai")
        self.assertFalse(fatura.gz_nfse_automatica_pendente)
