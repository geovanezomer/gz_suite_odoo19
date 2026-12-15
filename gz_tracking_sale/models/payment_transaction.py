# -*- coding: utf-8 -*-
"""A compra nasce do PAGAMENTO APROVADO — não da página de confirmação.

Assim o Pix e o boleto pagos depois (quando o aviso do banco chega)
também viram venda, e recarregar a confirmação não gera outra."""
from odoo import fields, models


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    gz_trk_avisado = fields.Char(copy=False, readonly=True,
                                 help="Estados já enviados ao rastreamento.")

    def _gz_trk_marcar(self, estado):
        """True na PRIMEIRA vez que este estado é avisado nesta transação."""
        marcados = {x for x in (self.gz_trk_avisado or "").split(",") if x}
        if estado in marcados:
            return False
        self.sudo().gz_trk_avisado = ",".join(sorted(marcados | {estado}))
        return True

    def _gz_trk_status(self, nome, estado):
        for tx in self:
            pedidos = tx.sale_order_ids.filtered("website_id")
            if not pedidos or not tx._gz_trk_marcar(estado):
                continue
            for pedido in pedidos.sudo():
                tx.env["gz.tracking"]._gz_emitir(
                    nome, website=pedido.website_id, chave="%s.%s" % (pedido.name, tx.id),
                    custom={"value": round(tx.amount, 2), "currency": tx.currency_id.name,
                            "order_id": pedido.name,
                            "content_name": tx.provider_id.name},
                    ga4={"value": round(tx.amount, 2), "currency": tx.currency_id.name,
                         "payment_type": tx.provider_id.name},
                    dados=pedido._gz_trk_dados(), contexto=pedido.gz_trk_contexto or {},
                    origem="payment.transaction,%s" % tx.id, navegador=False)

    def _set_done(self, *args, **kwargs):
        res = super()._set_done(*args, **kwargs)
        for tx in self.filtered(lambda t: t.state == "done"):
            tx.sale_order_ids.filtered("website_id")._gz_trk_compra()
        return res

    def _set_pending(self, *args, **kwargs):
        res = super()._set_pending(*args, **kwargs)
        self.filtered(lambda t: t.state == "pending")._gz_trk_status("PaymentPending", "pending")
        return res

    def _set_error(self, *args, **kwargs):
        res = super()._set_error(*args, **kwargs)
        self.filtered(lambda t: t.state == "error")._gz_trk_status("PaymentFailed", "error")
        return res
