# -*- coding: utf-8 -*-
"""Pedido: origem, contexto do comprador e a COMPRA — uma vez por pedido."""
import logging

from odoo import fields, models
from odoo.http import request

from odoo.addons.gz_tracking.models.gz_tracking import site_da_requisicao

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    _name = "sale.order"
    _inherit = ["sale.order", "gz.tracking.atribuicao.mixin"]

    gz_trk_purchase_event_id = fields.Char(
        "Compra enviada ao rastreamento", copy=False, readonly=True,
        help="Preenchido quando a compra é enviada: garante que ela saia uma "
             "vez só, mesmo com a página de confirmação recarregada.")
    gz_trk_contexto = fields.Json(copy=False)

    # ── Dados para os eventos ─────────────────────────────────────────
    def _gz_trk_dados(self):
        self.ensure_one()
        return self.env["gz.tracking"]._gz_dados_parceiro(self.partner_id)

    def _gz_trk_linhas(self):
        return self.order_line.filtered(
            lambda l: not l.display_type and not getattr(l, "is_delivery", False)
            and l.product_id)

    def _gz_trk_meta(self):
        self.ensure_one()
        linhas = self._gz_trk_linhas()
        return {
            "value": round(self.amount_total, 2),
            "currency": self.currency_id.name,
            "content_type": "product",
            "content_ids": [str(l.product_id.id) for l in linhas],
            "contents": [{"id": str(l.product_id.id), "quantity": l.product_uom_qty,
                          "item_price": round(l.price_reduce_taxinc, 2)} for l in linhas],
            "num_items": int(sum(linhas.mapped("product_uom_qty"))),
            "order_id": self.name,
        }

    def _gz_trk_ga4(self, com_transacao=False):
        self.ensure_one()
        linhas = self._gz_trk_linhas()
        params = {
            "currency": self.currency_id.name,
            "value": round(self.amount_total, 2),
            "items": [{
                "item_id": str(l.product_id.default_code or l.product_id.id),
                "item_name": l.product_id.display_name,
                "item_category": l.product_id.categ_id.name,
                "price": round(l.price_reduce_taxinc, 2),
                "quantity": l.product_uom_qty,
            } for l in linhas],
        }
        if com_transacao:
            params.update({"transaction_id": self.name,
                           "tax": round(self.amount_tax, 2),
                           "affiliation": self.company_id.name})
        return params

    def _gz_trk_guardar_contexto(self):
        """Guarda IP, navegador e cookies do comprador enquanto ELE está na
        requisição: o aviso do Pix chega depois, pela requisição do banco."""
        contexto = self.env["gz.tracking"]._gz_contexto() if site_da_requisicao() else {}
        if contexto:
            self.sudo().write({"gz_trk_contexto": contexto})

    # ── A compra ──────────────────────────────────────────────────────
    def _gz_trk_compra(self):
        """Purchase — uma vez por pedido (id fixo: "Purchase.S00042").

        Chamado DENTRO da confirmação do pagamento (aviso do banco) e da
        confirmação do pedido pela equipe: nada aqui pode interromper
        esses fluxos. Cada pedido num ponto de salvamento próprio."""
        for order in self.sudo():
            if order.gz_trk_purchase_event_id or not order.website_id:
                continue
            try:
                with self.env.cr.savepoint():
                    order._gz_trk_compra_um()
            except Exception:  # noqa: BLE001 — o pagamento nunca depende disto
                _logger.exception("gz_tracking: compra de %s não registrada", order.name)

    def _gz_trk_compra_um(self):
        self.ensure_one()
        # O comprador está nesta requisição (rota do site, o carrinho é o
        # dele)? Vale o contexto dela. Senão (aviso do banco, equipe no
        # Odoo), o guardado no checkout. `request.cart` só existe em rota
        # do site — por isso a checagem do site vem antes.
        do_comprador = bool(site_da_requisicao()) and getattr(request, "cart", None) == self
        contexto = None if do_comprador else (self.gz_trk_contexto or {})
        event_id = self.env["gz.tracking"]._gz_emitir(
            "Purchase", website=self.website_id, chave=self.name,
            custom=self._gz_trk_meta(), ga4=self._gz_trk_ga4(True),
            dados=self._gz_trk_dados(), contexto=contexto,
            origem="sale.order,%s" % self.id, navegador=do_comprador)
        if event_id:
            self.gz_trk_purchase_event_id = event_id

    def action_confirm(self):
        res = super().action_confirm()
        # Pedido de valor zero (inscrição gratuita pela loja) não tem
        # pagamento: a confirmação é a compra.
        self.filtered(lambda o: o.website_id and not o.amount_total)._gz_trk_compra()
        return res
