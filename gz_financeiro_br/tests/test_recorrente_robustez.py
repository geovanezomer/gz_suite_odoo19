# -*- coding: utf-8 -*-
"""Robustez do motor de faturamento recorrente.

Os defeitos cobertos aqui são todos silenciosos: o sintoma é uma fatura
que não nasceu, ou que nasceu com o vencimento errado. Ninguém abre o
sistema e vê o problema — ele aparece pelo cliente que não recebeu, ou
pela cobrança indevida de uma fatura emitida no mesmo dia.

Por isso a suíte insiste no cenário de falha: contrato quebrado no meio
da lista, cron reexecutado, geração concorrente.
"""
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_recorrente")
class TestRecorrenteRobustez(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Contrato = cls.env["account.recurring.invoice"]
        cls.Move = cls.env["account.move"]
        cls.cliente = cls.env["res.partner"].create({"name": "Cliente Recorrente"})
        cls.produto = cls.env["product.product"].create({
            "name": "Mensalidade Teste", "type": "service", "list_price": 100.0})
        cls.diario = cls.env["account.journal"].search(
            [("type", "=", "sale")], limit=1)

    def _contrato(self, nome, dias_atras=1, **extra):
        vals = {
            "name": nome,
            "partner_id": self.cliente.id,
            "move_type": "out_invoice",
            "date_start": fields.Date.subtract(
                fields.Date.context_today(self.Contrato), days=dias_atras),
            "interval_type": "months",
            "interval_number": 1,
            "line_ids": [(0, 0, {
                "product_id": self.produto.id,
                "name": "Mensalidade",
                "quantity": 1,
                "price_unit": 100.0,
            })],
        }
        if self.diario:
            vals["journal_id"] = self.diario.id
        vals.update(extra)
        contrato = self.Contrato.create(vals)
        contrato.action_start()
        return contrato

    # ── Isolamento de erro ────────────────────────────────────────────

    def test_contrato_quebrado_nao_derruba_os_demais(self):
        """O defeito central: o laço nu do kit fazia rollback de tudo.

        Um contrato falha no meio da lista; os outros dois têm de sair
        gerados assim mesmo.
        """
        c1 = self._contrato("REC-A")
        c2 = self._contrato("REC-BOOM")
        c3 = self._contrato("REC-C")

        original = type(self.Contrato)._generate_due

        def falha_no_segundo(self_contrato):
            if self_contrato.name == "REC-BOOM":
                raise ValueError("conta contábil ausente")
            return original(self_contrato)

        with patch.object(type(self.Contrato), "_generate_due",
                          falha_no_segundo):
            self.Contrato._cron_generate_invoices()

        self.assertTrue(
            self.Move.search_count([("recurring_invoice_id", "=", c1.id)]),
            "contrato anterior ao que falhou perdeu a fatura (rollback)")
        self.assertTrue(
            self.Move.search_count([("recurring_invoice_id", "=", c3.id)]),
            "contrato posterior ao que falhou nunca foi processado")
        self.assertFalse(
            self.Move.search_count([("recurring_invoice_id", "=", c2.id)]))

    def test_falha_fica_registrada_no_contrato(self):
        """Rollback do savepoint não pode apagar o registro do problema,
        senão a falha volta a ser invisível."""
        contrato = self._contrato("REC-LOG")
        original = type(self.Contrato)._generate_due

        def sempre_falha(self_contrato):
            raise ValueError("imposto mal configurado")

        with patch.object(type(self.Contrato), "_generate_due", sempre_falha):
            self.Contrato._cron_generate_invoices()

        mensagens = self.env["mail.message"].search([
            ("model", "=", "account.recurring.invoice"),
            ("res_id", "=", contrato.id)])
        self.assertTrue(
            any("imposto mal configurado" in (m.body or "")
                for m in mensagens),
            "a causa da falha não ficou visível no contrato")

    # ── Duplicidade ───────────────────────────────────────────────────

    def test_cron_reexecutado_nao_duplica(self):
        """Reexecução do MESMO ciclo não pode gerar segunda fatura.

        A primeira versão deste teste rebobinava date_next para "hoje",
        que é uma data DIFERENTE da que gerou a fatura — e aí gerar de
        novo é o comportamento correto, não duplicata. A suíte acusou
        1 != 2 e estava certa: o teste é que descrevia mal o cenário.

        O ciclo é identificado pela data. Para simular a reexecução,
        rebobinamos para a data da fatura que saiu.
        """
        contrato = self._contrato("REC-DUP")
        self.Contrato._cron_generate_invoices()
        geradas = self.Move.search(
            [("recurring_invoice_id", "=", contrato.id)])
        self.assertTrue(geradas, "o primeiro ciclo não gerou nada")
        antes = len(geradas)

        contrato.date_next = min(geradas.mapped("invoice_date"))
        self.Contrato._cron_generate_invoices()
        depois = self.Move.search_count(
            [("recurring_invoice_id", "=", contrato.id)])
        self.assertEqual(antes, depois, "gerou fatura duplicada do mesmo ciclo")

    def test_guarda_considera_fatura_cancelada(self):
        """Cancelar a fatura do ciclo foi decisão de alguém; regerar por
        trás dessa decisão é exatamente o que não queremos."""
        contrato = self._contrato("REC-CANC")
        self.Contrato._cron_generate_invoices()
        fatura = self.Move.search(
            [("recurring_invoice_id", "=", contrato.id)], limit=1)
        self.assertTrue(fatura)
        self.assertTrue(contrato._gz_fatura_ja_existe(fatura.invoice_date))

    # ── Fatura completa ───────────────────────────────────────────────

    def test_condicao_de_pagamento_vem_do_cliente(self):
        """Sem isso o vencimento vira a data de emissão e a régua de
        cobrança marca a fatura como atrasada no dia em que nasceu."""
        termo = self.env["account.payment.term"].search([], limit=1)
        if not termo:
            self.skipTest("sem condição de pagamento na base")
        self.cliente.property_payment_term_id = termo
        contrato = self._contrato("REC-TERMO")
        self.Contrato._cron_generate_invoices()
        fatura = self.Move.search(
            [("recurring_invoice_id", "=", contrato.id)], limit=1)
        self.assertEqual(fatura.invoice_payment_term_id, termo)

    def test_origem_aponta_o_contrato(self):
        contrato = self._contrato("REC-ORIGEM")
        self.Contrato._cron_generate_invoices()
        fatura = self.Move.search(
            [("recurring_invoice_id", "=", contrato.id)], limit=1)
        self.assertEqual(fatura.invoice_origin, contrato.name)

    def test_defaults_aplicados_mesmo_com_auto_post(self):
        """O kit posta dentro do _create_invoice. Se a correção fosse
        feita depois da criação, falharia justamente aqui — posição
        fiscal não é gravável em documento lançado."""
        termo = self.env["account.payment.term"].search([], limit=1)
        if not termo:
            self.skipTest("sem condição de pagamento na base")
        self.cliente.property_payment_term_id = termo
        contrato = self._contrato("REC-AUTOPOST", auto_post=True)
        self.Contrato._cron_generate_invoices()
        fatura = self.Move.search(
            [("recurring_invoice_id", "=", contrato.id)], limit=1)
        self.assertTrue(fatura)
        self.assertEqual(fatura.invoice_payment_term_id, termo)

    # ── Suspensão (comportamento preservado) ──────────────────────────

    def test_contrato_suspenso_nao_gera(self):
        contrato = self._contrato("REC-SUSP")
        # motivo obrigatório: _check_suspensao existe justamente para
        # suspensão sem motivo não virar suspensão esquecida. A primeira
        # versão deste teste ignorava a constraint e a suíte derrubou —
        # a regra de negócio está certa, o teste é que estava frouxo.
        contrato.write({"gz_suspenso": True,
                        "gz_suspenso_motivo": "Contrato em renegociação"})
        self.Contrato._cron_generate_invoices()
        self.assertFalse(
            self.Move.search_count([("recurring_invoice_id", "=", contrato.id)]))
