# -*- coding: utf-8 -*-
"""Repasse das taxas do parcelamento ao comprador (29/09/2026)."""
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "asaas_parcelamento")
class TestParcelamentoJuros(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = cls.env["payment.provider"].search([("code", "=", "asaas_novo")], limit=1)

    def setUp(self):
        super().setUp()
        if not self.provider:
            self.skipTest("Provider asaas_novo não instalado nesta base.")
        self.provider._asaas_faixas_padrao()
        self.provider.write({"asaas_repassar_taxas": True, "asaas_sem_juros_ate": 3,
                             "asaas_max_installments": 12})

    def test_sem_juros_ate_o_limite(self):
        for n in (1, 2, 3):
            self.assertEqual(self.provider._asaas_parcelamento_total(100.0, n), (100.0, 0.0))

    def test_seis_vezes_a_loja_recebe_o_pedido_inteiro(self):
        total, acrescimo = self.provider._asaas_parcelamento_total(100.0, 6)
        self.assertEqual(total, 103.06)        # (100 + 0,49) / (1 - 2,49%)
        self.assertEqual(acrescimo, 3.06)
        liquido = total * (1 - 0.0249) - 0.49
        self.assertGreaterEqual(round(liquido, 2), 100.0, "a loja recebe o valor do pedido")

    def test_repasse_desligado_nao_muda_nada(self):
        self.provider.asaas_repassar_taxas = False
        self.assertEqual(self.provider._asaas_parcelamento_total(100.0, 12), (100.0, 0.0))

    def test_opcoes_do_seletor(self):
        opcoes = self.provider._asaas_opcoes_parcelamento(100.0)
        self.assertEqual(len(opcoes), 12)
        self.assertFalse(opcoes[2]["juros"], "3x sem juros")
        self.assertTrue(opcoes[5]["juros"])
        self.assertEqual(opcoes[5]["total"], 103.06)

    def _tx_com_pedido(self):
        cliente = self.env["res.partner"].create({"name": "Comprador Parcelado"})
        servico = self.env["product.product"].create({
            "name": "Ingresso Teste", "type": "service", "list_price": 100.0,
            "taxes_id": [(5, 0, 0)]})
        pedido = self.env["sale.order"].create({
            "partner_id": cliente.id,
            "order_line": [(0, 0, {"product_id": servico.id, "product_uom_qty": 1,
                                   "price_unit": 100.0, "tax_ids": [(5, 0, 0)]})]})
        tx = self.env["payment.transaction"].create({
            "provider_id": self.provider.id, "reference": "GZ-PARC-%s" % pedido.id,
            "amount": 100.0, "partner_id": cliente.id,
            "currency_id": self.env.company.currency_id.id,
            "sale_order_ids": [(6, 0, pedido.ids)]})
        return tx, pedido

    def test_linha_de_juros_no_pedido_e_valor_da_transacao(self):
        tx, pedido = self._tx_com_pedido()
        tx._asaas_aplicar_juros_parcelamento(6)
        linha = pedido.order_line.filtered(
            lambda l: l.product_id == self.provider.asaas_produto_juros_id)
        self.assertEqual(len(linha), 1)
        self.assertAlmostEqual(pedido.amount_total, 103.06, places=2)
        self.assertAlmostEqual(tx.amount, pedido.amount_total, places=2,
                               msg="a transação bate com o pedido (o Odoo exige para confirmar)")
        # O comprador volta e escolhe 2x (sem juros): a linha sai.
        tx._asaas_aplicar_juros_parcelamento(2)
        self.assertFalse(pedido.order_line.filtered(
            lambda l: l.product_id == self.provider.asaas_produto_juros_id))
        self.assertAlmostEqual(tx.amount, 100.0, places=2)

    def test_parcelas_fora_do_limite(self):
        tx, _pedido = self._tx_com_pedido()
        with self.assertRaises(ValidationError):
            tx._asaas_aplicar_juros_parcelamento(13)
