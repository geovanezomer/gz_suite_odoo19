# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import http
from odoo.http import request

from odoo.addons.website_sale.controllers.main import WebsiteSale


class GzEventCheckoutRedirect(WebsiteSale):
    """Pula a tela de endereço (/shop/address) e vai direto para o
    pagamento quando o pedido é elegível ao checkout simplificado de
    eventos (event.gz_simplify_checkout) E o parceiro já tem os dados
    mínimos exigidos (nome, e-mail, telefone, CPF, CEP) — coletados no
    modal de inscrição do evento (ver controllers/event_registration.py
    e models/res_partner.py).

    Inspirado no comportamento do módulo website_event_quick_checkout
    (desinstalado do site), mas usando nosso próprio critério de
    elegibilidade por evento em vez de um critério genérico "é ingresso
    pago", e sem a página/formulário/banner próprios daquele módulo — o
    modal de inscrição do evento já resolve a coleta de dados, então
    aqui só falta o redirecionamento em si.

    Odoo mescla, em tempo de execução, todas as subclasses de
    controllers que descendem (mesmo que indiretamente, por módulos
    diferentes) da mesma árvore de Controller — por isso métodos como
    _get_mandatory_billing_address_fields, definidos em
    controllers/checkout.py (GzPortalCheckout, que desce de
    L10nBRPortalAccount), continuam disponíveis aqui mesmo essa classe
    descendo de WebsiteSale por um caminho Python diferente.
    """

    def _gz_partner_ready_for_payment(self, partner):
        website_user_partner = request.website.user_id.sudo().partner_id
        if not partner or partner.id == website_user_partner.id:
            return False
        required_fields = self._get_mandatory_billing_address_fields(partner.country_id)
        return all(partner[field_name] for field_name in required_fields)

    def _gz_redirect_to_payment_if_ready(self, order):
        if not order or not order._gz_is_simplified_checkout_eligible():
            return None
        partner = order.partner_id
        if not self._gz_partner_ready_for_payment(partner):
            return None
        order.sudo().write({
            'partner_invoice_id': partner.id,
            'partner_shipping_id': partner.id,
        })
        return request.redirect('/shop/payment')

    @http.route(['/shop/checkout'], type='http', auth='public', website=True, sitemap=False)
    def shop_checkout(self, **query_params):
        redirection = self._gz_redirect_to_payment_if_ready(request.cart)
        if redirection:
            return redirection
        return super().shop_checkout(**query_params)

    @http.route(['/shop/address'], type='http', auth='public', website=True, sitemap=False)
    def shop_address(self, **query_params):
        # Nunca sequestra edição explícita de endereço (ex: trocar
        # endereço de cobrança já salvo) — só intercepta a navegação
        # "normal" do checkout.
        if query_params.get('partner_id') or query_params.get('address_type'):
            return super().shop_address(**query_params)
        redirection = self._gz_redirect_to_payment_if_ready(request.cart)
        if redirection:
            return redirection
        return super().shop_address(**query_params)
