# -*- coding: utf-8 -*-
import logging

from odoo import fields, http
from odoo.http import request
from odoo.exceptions import ValidationError

from ..models.payment_transaction import (
    ASAAS_POLL_THROTTLE_S,
    ASAAS_POLL_TIMEOUT_S,
)

_logger = logging.getLogger(__name__)


class AsaasPaymentController(http.Controller):

    @http.route('/payment/asaas/payments', type='jsonrpc', auth='public')
    def asaas_direct_payment(
        self,
        reference,
        holder_name,
        card_number,
        expiry_month,
        expiry_year,
        ccv,
        cpf_cnpj,
        postal_code,
        phone,
        email,
        address_number,
        installments,
    ):
        tx_sudo = request.env['payment.transaction'].sudo()._search_by_reference(
            'asaas_novo', {'reference': reference}
        )
        payload = tx_sudo._asaas_prepare_direct_card_payload({
            'holder_name': holder_name,
            'card_number': card_number,
            'expiry_month': expiry_month,
            'expiry_year': expiry_year,
            'ccv': ccv,
            'cpf_cnpj': cpf_cnpj,
            'postal_code': postal_code,
            'phone': phone,
            'email': email,
            'address_number': address_number,
            'installments': installments,
        }, request.httprequest.remote_addr)
        # Com autocorreção do cliente (29/09/2026): o código de cliente de
        # OUTRA conta do Asaas dava "Customer inválido" no cartão.
        response_content = tx_sudo._asaas_enviar_cobranca(payload)
        tx_sudo._asaas_store_payment_data(response_content, billing_type='CREDIT_CARD')
        tx_sudo._asaas_apply_status(response_content.get('status') or '')
        return {'status': response_content.get('status'), 'payment_id': response_content.get('id')}

    @http.route('/payment/asaas/pix', type='jsonrpc', auth='public')
    def asaas_direct_pix(self, reference):
        tx_sudo = request.env['payment.transaction'].sudo()._search_by_reference(
            'asaas_novo', {'reference': reference}
        )
        if not tx_sudo:
            raise ValidationError('Transação PIX não encontrada.')

        if tx_sudo.asaas_payment_id:
            response_content = tx_sudo.provider_id._get_asaas_client().get_payment(tx_sudo.asaas_payment_id)
        else:
            response_content = tx_sudo._asaas_create_payment()

        tx_sudo._asaas_apply_status(response_content.get('status') or '')

        if tx_sudo.asaas_payment_id and not tx_sudo.asaas_pix_qrcode:
            qr_data = tx_sudo.provider_id._get_asaas_client().get_pix_qrcode(tx_sudo.asaas_payment_id)
            tx_sudo.write({
                'asaas_pix_qrcode': qr_data.get('payload'),
                'asaas_pix_qrcode_image': qr_data.get('encodedImage'),
            })

        return {
            'status': tx_sudo.asaas_status or response_content.get('status'),
            'payment_id': tx_sudo.asaas_payment_id,
            'invoice_url': tx_sudo.asaas_invoice_url,
            'pix_qrcode': tx_sudo.asaas_pix_qrcode,
            'pix_qrcode_image': tx_sudo.asaas_pix_qrcode_image,
        }

    @http.route('/payment/asaas/boleto', type='jsonrpc', auth='public')
    def asaas_direct_boleto(self, reference):
        tx_sudo = request.env['payment.transaction'].sudo()._search_by_reference(
            'asaas_novo', {'reference': reference}
        )
        if not tx_sudo:
            raise ValidationError('Transacao boleto nao encontrada.')

        client = tx_sudo.provider_id._get_asaas_client()
        if tx_sudo.asaas_payment_id:
            response_content = client.get_payment(tx_sudo.asaas_payment_id)
        else:
            response_content = tx_sudo._asaas_create_payment()

        tx_sudo._asaas_apply_status(response_content.get('status') or '')
        tx_sudo._asaas_sync_boleto_data(client=client)

        return {
            'status': tx_sudo.asaas_status or response_content.get('status'),
            'payment_id': tx_sudo.asaas_payment_id,
            'invoice_url': tx_sudo.asaas_invoice_url,
            'bank_slip_url': tx_sudo.asaas_bank_slip_url,
            'identification_field': tx_sudo.asaas_boleto_identification_field,
            'due_date': str(tx_sudo.asaas_due_date or ''),
        }

    @http.route('/payment/asaas/status', type='jsonrpc', auth='public')
    def asaas_payment_status(self, reference):
        """Consulta de status do checkout. Precisa ser BARATA.

        O navegador chama isto de poucos em poucos segundos enquanto o
        modal do PIX esta aberto. A versao anterior batia na API do Asaas
        a cada chamada, com timeout de 30s, e ainda chamava _post_process()
        — segurando um worker por requisicao. Com dois workers, dois
        checkouts abertos congelavam o Odoo inteiro.

        Agora: le do banco por padrao, consulta a API no maximo a cada
        ASAAS_POLL_THROTTLE_S segundos, com timeout curto, e desiste na
        hora se o webhook estiver mexendo na mesma transacao.
        """
        tx_sudo = request.env['payment.transaction'].sudo()._search_by_reference(
            'asaas_novo', {'reference': reference}
        )
        if not tx_sudo:
            raise ValidationError('Transacao Asaas nao encontrada.')

        # Estado final ja alcancado: responde do banco, sem tocar na rede.
        if tx_sudo.state in ('done', 'authorized', 'cancel', 'error'):
            return self._asaas_status_payload(tx_sudo)

        if not tx_sudo.asaas_payment_id:
            return self._asaas_status_payload(tx_sudo)

        agora = fields.Datetime.now()
        ultimo = tx_sudo.asaas_last_poll
        if ultimo and (agora - ultimo).total_seconds() < ASAAS_POLL_THROTTLE_S:
            return self._asaas_status_payload(tx_sudo)

        # Se o webhook esta processando esta transacao agora, nao espera:
        # devolve o que tem. Esperar o lock seria segurar o worker.
        if not tx_sudo._asaas_try_lock():
            return self._asaas_status_payload(tx_sudo)

        tx_sudo.asaas_last_poll = agora
        try:
            client = tx_sudo.provider_id._get_asaas_client()
            dados = client.get_payment(
                tx_sudo.asaas_payment_id, timeout=ASAAS_POLL_TIMEOUT_S)
            tx_sudo._asaas_apply_status(dados.get('status') or '')
        except Exception:
            # Falha de rede nao pode derrubar o checkout: o cliente
            # continua vendo o QR Code e o webhook ainda vai chegar.
            _logger.warning(
                'Asaas: falha ao consultar status da tx %s', tx_sudo.reference,
                exc_info=True)

        return self._asaas_status_payload(tx_sudo)

    @staticmethod
    def _asaas_status_payload(tx_sudo):
        return {
            'tx_state': tx_sudo.state,
            'asaas_status': tx_sudo.asaas_status,
            'is_post_processed': getattr(tx_sudo, 'is_post_processed', False),
        }