# -*- coding: utf-8 -*-
"""Eventos do funil da loja, a partir dos dados reais do pedido."""
from odoo.http import request, route

from odoo.addons.website_sale.controllers.cart import Cart
from odoo.addons.website_sale.controllers.main import WebsiteSale


def _uma_vez_por_sessao(chave):
    vistos = set(request.session.get("gz_trk_vistos") or [])
    if chave in vistos:
        return False
    vistos.add(chave)
    request.session["gz_trk_vistos"] = list(vistos)[-100:]
    return True


def _trk():
    return request.env["gz.tracking"].sudo()


class GzTrackingWebsiteSale(WebsiteSale):

    @route()
    def product(self, product, category=None, pricelist=None, **kwargs):
        try:
            variante = product.product_variant_id
            preco = (variante.lst_price if variante else 0.0) or product.list_price
            moeda = request.website.currency_id.name
            _trk()._gz_emitir(
                "ViewContent",
                custom={"content_ids": [str(variante.id or product.id)], "content_type": "product",
                        "content_name": product.name, "content_category": product.categ_id.name,
                        "value": round(preco, 2), "currency": moeda},
                ga4={"currency": moeda, "value": round(preco, 2), "items": [{
                    "item_id": str(product.default_code or variante.id or product.id),
                    "item_name": product.name, "item_category": product.categ_id.name,
                    "price": round(preco, 2), "quantity": 1}]},
                origem="product.template,%s" % product.id)
        except Exception:  # noqa: BLE001 — a página do produto nunca depende disto
            pass
        return super().product(product, category=category, pricelist=pricelist, **kwargs)

    @route()
    def shop_checkout(self, *args, **kwargs):
        pedido = request.cart
        if pedido and pedido.order_line and _uma_vez_por_sessao("ic.%s" % pedido.id):
            pedido._gz_trk_guardar_contexto()
            _trk()._gz_emitir("InitiateCheckout", custom=pedido._gz_trk_meta(),
                              ga4=pedido._gz_trk_ga4(), dados=pedido._gz_trk_dados(),
                              chave="%s.%s" % (pedido.name, (request.session.sid or "")[:8]),
                              origem="sale.order,%s" % pedido.id)
        return super().shop_checkout(*args, **kwargs)

    @route()
    def shop_payment(self, **post):
        pedido = request.cart
        if pedido and pedido.order_line and _uma_vez_por_sessao("api.%s" % pedido.id):
            pedido._gz_trk_guardar_contexto()
            _trk()._gz_emitir("AddPaymentInfo", custom=pedido._gz_trk_meta(),
                              ga4=pedido._gz_trk_ga4(), dados=pedido._gz_trk_dados(),
                              chave="%s.%s" % (pedido.name, (request.session.sid or "")[:8]),
                              origem="sale.order,%s" % pedido.id)
        return super().shop_payment(**post)

    @route()
    def shop_payment_confirmation(self, **post):
        pedido_id = request.session.get("sale_last_order_id")
        if pedido_id:
            pedido = request.env["sale.order"].sudo().browse(pedido_id).exists()
            if pedido:
                if not pedido.gz_trk_purchase_event_id and pedido.state == "sale" \
                        and not pedido.amount_total:
                    pedido._gz_trk_compra()
                elif pedido.gz_trk_purchase_event_id and \
                        _uma_vez_por_sessao("pv.%s" % pedido.id):
                    # A compra já saiu pelo servidor (pagamento aprovado):
                    # o Pixel e o dataLayer a veem agora, com o MESMO id.
                    sessao = list(request.session.get("gz_trk_eventos") or [])
                    sessao.append({
                        "name": "Purchase", "id": pedido.gz_trk_purchase_event_id,
                        "meta": pedido._gz_trk_meta(), "ga4": pedido._gz_trk_ga4(True),
                        "user": {}})
                    request.session["gz_trk_eventos"] = sessao
        return super().shop_payment_confirmation(**post)


class GzTrackingCart(Cart):

    @route()
    def add_to_cart(self, *args, **kwargs):
        resultado = super().add_to_cart(*args, **kwargs)
        try:
            itens = (resultado or {}).get("tracking_info") or []
            if itens:
                moeda = itens[0].get("currency") or request.website.currency_id.name
                valor = round(sum((i.get("price") or 0) * (i.get("quantity") or 0)
                                  for i in itens), 2)
                _trk()._gz_emitir(
                    "AddToCart",
                    custom={"content_type": "product", "currency": moeda, "value": valor,
                            "content_ids": [str(i.get("item_id")) for i in itens],
                            "contents": [{"id": str(i.get("item_id")),
                                          "quantity": i.get("quantity"),
                                          "item_price": i.get("price")} for i in itens],
                            "content_name": itens[0].get("item_name")},
                    ga4={"currency": moeda, "value": valor, "items": [{
                        "item_id": str(i.get("item_id")), "item_name": i.get("item_name"),
                        "item_category": i.get("item_category"), "price": i.get("price"),
                        "quantity": i.get("quantity")} for i in itens]},
                    origem="sale.order,%s" % (request.cart.id if request.cart else 0))
        except Exception:  # noqa: BLE001 — o carrinho nunca depende disto
            pass
        return resultado
