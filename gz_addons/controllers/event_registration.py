# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Checkout simplificado de eventos — captura CPF/CEP no modal de
inscrição e enriquece o parceiro da venda antes do checkout, pra que o
Odoo considere o endereço "completo" (via _needs_customer_address, já
sobrescrito em models/sale_order.py) e o cliente vá direto pro pagamento
sem passar pela tela intermediária de endereço.

Nome/e-mail/telefone NÃO são extraídos adivinhando o nome do campo no
POST bruto — os campos nativos do modal (name/email/phone) são
renderizados pelo Odoo como perguntas de evento, com nome de campo no
formato "{índice}-{tipo}-{id_da_pergunta}" (3 partes; o id da pergunta
varia por evento/banco, então não dá pra prever um nome fixo tipo
"1-name"). Em vez de arriscar isso, lemos o valor já corretamente
processado no registro event.registration recém-criado pelo próprio
Odoo (super().registration_confirm() já criou e salvou esses dados de
forma nativa e confiável).

CPF/CEP são diferentes: são campos que NÓS mesmos declaramos no
template (views/gz_event_registration_fields.xml), com nomes fixos
"cpf"/"cep" que controlamos — por isso a extração tolerante por
substring em _gz_extract_cpf_cep_from_post funciona sem ambiguidade.
"""
import logging

from odoo import http
from odoo.addons.website_event.controllers.main import WebsiteEventController
from odoo.http import request

_logger = logging.getLogger(__name__)


class GzEventRegistrationController(WebsiteEventController):

    def _gz_extract_cpf_cep_from_post(self, post):
        """Procura CPF/CEP no post de forma tolerante a diferentes
        convenções de nome de campo — evita depender de acertar de
        primeira o nome exato usado pelo template do modal."""
        cpf = cep = None
        for key, value in post.items():
            key_lower = key.lower()
            if not value:
                continue
            if cpf is None and ('cpf' in key_lower or key_lower.endswith('-vat')):
                cpf = value
            if cep is None and ('cep' in key_lower or key_lower.endswith('-zip')):
                cep = value
        if cpf is None or cep is None:
            _logger.warning(
                "GZ Eventos: checkout simplificado — CPF ou CEP não "
                "encontrado no POST do formulário de inscrição. Chaves "
                "recebidas: %s. Confira o nome real dos campos no HTML "
                "renderizado do modal e ajuste "
                "_gz_extract_cpf_cep_from_post.",
                list(post.keys()),
            )
        return cpf, cep

    def _gz_get_latest_registration(self, event):
        """Busca o registro de inscrição recém-criado para este evento,
        vinculado ao visitante da requisição atual — é daí que tiramos
        nome/e-mail/telefone já processados corretamente pelo Odoo,
        em vez de adivinhar o nome do campo no POST bruto."""
        visitor = request.env['website.visitor']._get_visitor_from_request()
        if not visitor:
            return request.env['event.registration']
        return request.env['event.registration'].sudo().search([
            ('event_id', '=', event.id),
            ('visitor_id', '=', visitor.id),
        ], order='id desc', limit=1)

    @http.route()
    def registration_confirm(self, event, **post):
        cpf, cep = self._gz_extract_cpf_cep_from_post(post)

        response = super().registration_confirm(event, **post)

        simplified_enabled = bool(
            getattr(event, 'gz_simplify_checkout', False)
        )
        if not simplified_enabled or not (cpf or cep):
            return response

        try:
            cart = getattr(request, 'cart', None)
            if not cart or not cart.partner_id:
                _logger.info(
                    "GZ Eventos: checkout simplificado — nenhum carrinho/"
                    "pedido ativo encontrado após confirmar inscrição do "
                    "evento '%s'; nada a enriquecer (provável evento "
                    "gratuito, sem sale.order).", event.name,
                )
                return response

            registration = self._gz_get_latest_registration(event)
            if registration:
                name = registration.name or cart.partner_id.name
                email = registration.email or cart.partner_id.email
                phone = registration.phone or cart.partner_id.phone
            else:
                # Não deveria acontecer (super() já criou o registro),
                # mas não trava a inscrição por causa disso — só avisa.
                _logger.warning(
                    "GZ Eventos: checkout simplificado — não encontrei o "
                    "registro de inscrição recém-criado do evento '%s' "
                    "para extrair nome/e-mail/telefone; usando os dados "
                    "que já estavam no carrinho (podem estar "
                    "desatualizados).", event.name,
                )
                name = cart.partner_id.name
                email = cart.partner_id.email
                phone = cart.partner_id.phone

            partner = request.env['res.partner']._gz_find_or_create_event_partner(
                name=name, email=email, phone=phone, cpf=cpf, cep=cep,
            )
            if partner and partner != cart.partner_id:
                cart.sudo().write({'partner_id': partner.id})
            _logger.info(
                "GZ Eventos: checkout simplificado aplicado ao pedido %s "
                "(parceiro %s).", cart.name, partner.name if partner else '?',
            )
        except Exception:  # noqa: BLE001 — nunca deve travar a inscrição
            _logger.exception(
                "GZ Eventos: falha ao enriquecer parceiro no checkout "
                "simplificado — a inscrição/pedido já foram criados "
                "normalmente pelo Odoo, só a simplificação do checkout "
                "não foi aplicada desta vez."
            )

        return response
