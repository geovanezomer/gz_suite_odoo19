# -*- coding: utf-8 -*-
"""Auditoria de 27/09/2026: o rastreamento em requisições que NÃO são do site.

No Odoo 19, `request.website` e `request.cart` só existem em rota do site.
No aviso de pagamento do banco e na equipe trabalhando no Odoo, acessá-los
dava erro — e derrubava a confirmação do pagamento. Os testes originais não
pegavam: rodam sem requisição nenhuma."""
from types import SimpleNamespace
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


def requisicao_do_odoo(env):
    """Requisição da equipe no Odoo: SEM `website` e SEM `cart`."""
    return SimpleNamespace(
        env=env, session={},
        httprequest=SimpleNamespace(path="/web/dataset/call_kw/sale.order/action_confirm",
                                    cookies={"gz_trk_attr": '{"l": {"s": "funcionario"}}'},
                                    headers={}, remote_addr="10.0.0.1", url="http://odoo/web"))


ALVOS = ("odoo.addons.gz_tracking.models.gz_tracking.request",
         "odoo.addons.gz_tracking.models.atribuicao.request",
         "odoo.addons.gz_tracking_sale.models.sale_order.request")


@tagged("post_install", "-at_install", "gz_tracking")
class TestForaDoSite(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env["website"].create({"name": "Loja Fora do Site"})
        cls.site.sudo().write({"gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
                               "gz_trk_meta_token": "TOKEN", "gz_trk_exigir_consentimento": False,
                               "gz_trk_ignorar_internos": True})
        cls.cliente = cls.env["res.partner"].create({"name": "Cliente Teste", "email": "c@t.com"})
        cls.produto = cls.env["product.product"].create({"name": "Ingresso", "type": "service"})

    def _com_requisicao_do_odoo(self):
        req = requisicao_do_odoo(self.env)
        return [patch(alvo, req) for alvo in ALVOS]

    def _pedido(self, preco):
        return self.env["sale.order"].create({
            "partner_id": self.cliente.id, "website_id": self.site.id,
            "order_line": [(0, 0, {"product_id": self.produto.id, "price_unit": preco})]})

    def test_equipe_confirma_pedido_gratuito_sem_erro_e_a_compra_sai(self):
        pedido = self._pedido(0.0)
        travas = self._com_requisicao_do_odoo()
        for t in travas:
            t.start()
        try:
            pedido.action_confirm()      # antes: AttributeError em request.website
        finally:
            for t in travas:
                t.stop()
        self.assertEqual(pedido.state, "sale")
        # Confirmada pela EQUIPE (usuário interno): mesmo assim a compra sai.
        self.assertTrue(pedido.gz_trk_purchase_event_id)

    def test_falha_no_rastreamento_nao_derruba_e_fica_visivel(self):
        pedido = self._pedido(0.0)
        with patch.object(type(self.env["gz.tracking"]), "_gz_emitir_interno",
                          side_effect=RuntimeError("quebrou")):
            pedido.action_confirm()
        self.assertEqual(pedido.state, "sale")
        falha = self.env["gz.tracking.event"].search([
            ("website_id", "=", self.site.id), ("estado", "=", "descartado"),
            ("resposta", "ilike", "quebrou")])
        self.assertTrue(falha, "a falha precisa aparecer no registro, não só no log")

    def test_pedido_da_equipe_nao_herda_a_origem_do_funcionario(self):
        travas = self._com_requisicao_do_odoo()
        for t in travas:
            t.start()
        try:
            pedido = self._pedido(10.0)
        finally:
            for t in travas:
                t.stop()
        self.assertFalse(pedido.gz_trk_ultimo_toque)
