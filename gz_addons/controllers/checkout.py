# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.http import request

from odoo.addons.l10n_br.controllers.portal import L10nBRPortalAccount


class GzPortalCheckout(L10nBRPortalAccount):
    """Checkout simplificado para eventos puramente on-line (Odoo 19).

    Arquitetura (lida direto do código-fonte do Odoo 19):
    - portal.CustomerPortal._get_mandatory_billing_address_fields() retorna
      apenas {'name', 'email'} quando _needs_address() é False — e
      WebsiteSale._needs_address() delega para
      sale.order._needs_customer_address(), que sobrescrevemos em
      models/sale_order.py para retornar False em carrinhos elegíveis.
    - l10n_latam_base readiciona {'vat', 'l10n_latam_identification_type_id'}
      (CPF/CNPJ) incondicionalmente — comportamento que queremos manter.
    - l10n_br adiciona {'street_name', 'street2', 'street_number', 'city_id'}
      via _get_mandatory_address_fields — que deixa de ser chamado quando
      _needs_address() é False. Rua/número/bairro/cidade somem sozinhos.

    Este controller só precisa de dois ajustes cirúrgicos:
    1. Readicionar 'phone' (WhatsApp é o canal principal) e 'zip' (CEP,
       mantido por exigência do cálculo de impostos da Reforma Tributária —
       IBS baseado em destino) aos obrigatórios de cobrança.
    2. Neutralizar o gatilho de _validate_address_values que exige o
       endereço COMPLETO caso o cliente preencha qualquer campo de endereço
       (o CEP fica visível e preenchido, o que dispararia a exigência de
       rua/cidade/etc. no fluxo padrão).

    Como a renderização do formulário, o RPC /my/address/country_info
    (validação JavaScript) e a validação server-side do submit consomem
    estes mesmos métodos, a simplificação vale automaticamente nas três
    camadas.

    Herdamos de L10nBRPortalAccount (e declaramos l10n_br no manifest) para
    garantir posição determinística no MRO: nossos métodos rodam antes dos
    da localização brasileira, independente da ordem de carga dos módulos.
    """

    def _gz_cart_is_simplified(self):
        cart = getattr(request, 'cart', None)
        return bool(cart and cart._gz_is_simplified_checkout_eligible())

    def _get_mandatory_billing_address_fields(self, country_sudo):
        mandatory_fields = super()._get_mandatory_billing_address_fields(country_sudo)
        if self._gz_cart_is_simplified():
            mandatory_fields |= {'phone', 'zip'}
        return mandatory_fields

    def _get_mandatory_address_fields(self, country_sudo):
        if self._gz_cart_is_simplified():
            # Conjunto mínimo: evita que o preenchimento do CEP dispare a
            # exigência do endereço completo em _validate_address_values.
            return {'zip'}
        return super()._get_mandatory_address_fields(country_sudo)
