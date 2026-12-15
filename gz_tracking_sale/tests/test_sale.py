# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_tracking")
class TestCompra(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env["website"].create({"name": "Loja Teste Rastreamento"})
        cls.site.sudo().write({"gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
                               "gz_trk_meta_token": "TOKEN", "gz_trk_exigir_consentimento": False})
        cls.cliente = cls.env["res.partner"].create(
            {"name": "Maria Clara Souza", "email": "maria@exemplo.com", "phone": "48999887766"})
        cls.produto = cls.env["product.product"].create(
            {"name": "Ingresso Workshop", "list_price": 150.0, "type": "service"})

    def _pedido(self, preco=150.0):
        return self.env["sale.order"].create({
            "partner_id": self.cliente.id, "website_id": self.site.id,
            "order_line": [(0, 0, {"product_id": self.produto.id, "product_uom_qty": 2,
                                   "price_unit": preco})]})

    def test_compra_uma_vez_por_pedido_com_dados_reais(self):
        pedido = self._pedido()
        pedido._gz_trk_compra()
        pedido._gz_trk_compra()   # recarregar a confirmação, aviso repetido do banco...
        eventos = self.env["gz.tracking.event"].search([("origem", "=", "sale.order,%s" % pedido.id),
                                                        ("name", "=", "Purchase")])
        self.assertEqual(len(eventos), 1)
        custom = eventos.payload["custom_data"]
        self.assertEqual(custom["value"], round(pedido.amount_total, 2))
        self.assertEqual(custom["order_id"], pedido.name)
        self.assertEqual(custom["contents"][0]["quantity"], 2)
        self.assertEqual(pedido.gz_trk_purchase_event_id, "Purchase.%s" % pedido.name)

    def test_pedido_gratuito_vira_compra_na_confirmacao(self):
        pedido = self._pedido(preco=0.0)
        pedido.action_confirm()
        self.assertTrue(pedido.gz_trk_purchase_event_id)

    def test_pedido_pago_nao_vira_compra_so_por_confirmar(self):
        pedido = self._pedido()
        pedido.action_confirm()
        self.assertFalse(pedido.gz_trk_purchase_event_id)   # espera o pagamento

    def test_pedido_fora_do_site_nao_entra(self):
        pedido = self._pedido()
        pedido.website_id = False
        pedido._gz_trk_compra()
        self.assertFalse(pedido.gz_trk_purchase_event_id)
