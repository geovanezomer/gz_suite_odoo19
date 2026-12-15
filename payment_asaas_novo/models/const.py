# -*- coding: utf-8 -*-
"""
Constantes para integração Asaas Payment Provider

Nota: Com Hosted Invoice (UNDEFINED billing type), o cliente escolhe o método
na página do Asaas, MAS as formas de pagamento precisam estar registradas
em payment.method para aparecerem no checkout Odoo.
"""

# Códigos padrão de métodos de pagamento suportados
DEFAULT_PAYMENT_METHOD_CODES = {
    'card',      # Cartão de Crédito/Débito
    'pix',       # PIX (instantâneo)
    'boleto',    # Boleto (até 3 dias)
}

# Mapeamento entre códigos Odoo e tipos de cobrança Asaas
PAYMENT_METHODS_MAPPING = {
    'card': 'CREDIT_CARD',
    'pix': 'PIX',
    'boleto': 'BOLETO',
}

# Informações descritivas por método
PAYMENT_METHODS_INFO = {
    'card': {
        'name': 'Cartão de Crédito',
        'asaas_type': 'CREDIT_CARD',
        'description': 'Pagamento com Cartão de Crédito',
        'supports_installments': True,
        'processing_time': 'Instantaneous',
    },
    'pix': {
        'name': 'PIX',
        'asaas_type': 'PIX',
        'description': 'Pagamento via PIX - Transferência em até 30 segundos',
        'supports_installments': False,
        'processing_time': '~30 seconds',
    },
    'boleto': {
        'name': 'Boleto Bancário',
        'asaas_type': 'BOLETO',
        'description': 'Boleto Bancário - Prazo até 3 dias úteis',
        'supports_installments': False,
        'processing_time': '1-3 business days',
    },
}

# Configurações de limites
INSTALLMENT_LIMITS = {
    'min_installments': 1,
    'max_installments': 12,
    'min_value_per_installment': 10.00,  # BRL
}

# Tipos de cobrança aceitos pela API Asaas
ASAAS_BILLING_TYPES = [
    'UNDEFINED',      # Cliente escolhe
    'BOLETO',         # Boleto Bancário
    'PIX',            # PIX
    'CREDIT_CARD',    # Cartão de Crédito
]

# Status de cobrança na API Asaas
ASAAS_CHARGE_STATUS = {
    'PENDING': 'Pendente',
    'RECEIVED': 'Recebido',
    'CONFIRMED': 'Confirmado',
    'OVERDUE': 'Vencido',
    'REFUNDED': 'Reembolsado',
    'REFUND_REQUESTED': 'Reembolso Solicitado',
    'REFUND_IN_PROGRESS': 'Reembolso em Progresso',
    'CHARGEBACK_REQUESTED': 'Chargeback Solicitado',
    'CHARGEBACK_DISPUTE': 'Chargeback em Disputa',
    'AWAITING_RISK_ANALYSIS': 'Aguardando Análise de Risco',
    'DUNNING_REQUESTED': 'Cobrança Solicitada',
    'DUNNING_RECEIVED': 'Cobrança Recebida',
    'DOCUMENT_SIGNED': 'Documento Assinado',
}

# Webhook events a serem monitorados
ASAAS_WEBHOOK_EVENTS = [
    'PAYMENT_CREATED',
    'PAYMENT_UPDATED',
    'PAYMENT_CONFIRMED',
    'PAYMENT_RECEIVED',
    'PAYMENT_ANTICIPATED',
    'PAYMENT_OVERDUE',
    'PAYMENT_DELETED',
    'PAYMENT_RESTORED',
    'PAYMENT_REFUNDED',
    'PAYMENT_REFUND_REQUESTED',
    'PAYMENT_CHARGEBACK_REQUESTED',
    'PAYMENT_CHARGEBACK_DISPUTE',
    'CUSTOMER_CREATED',
    'CUSTOMER_UPDATED',
    'CUSTOMER_DELETED',
    'CUSTOMER_RESTORED',
]
