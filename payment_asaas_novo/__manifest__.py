# -*- coding: utf-8 -*-
{
    "name": "Payment Provider: Asaas Novo",
    "version": "19.0.2.8.1",
    "category": "Accounting/Payment Providers",
    "summary": "Asaas payment integration: Boleto, PIX, Cartão, Parcelamento, Estornos e Links de Cobrança",
    "description": """
Asaas Payment Provider for Odoo 19
===================================
Integração completa com a API v3 do Asaas (https://docs.asaas.com).

Funcionalidades:
* Cobranças com BOLETO, PIX e CARTÃO DE CRÉDITO
* Parcelamento (installmentCount / installmentValue)
* Estornos (refund) totais e parciais
* Geração de Links de Pagamento
* QR Code PIX
* Webhooks de atualização de status
* Sandbox e Produção configuráveis
* Sincronização de clientes (res.partner -> Asaas customer)
    """,
    "author": "Custom Integration",
    "website": "https://docs.asaas.com",
    "license": "LGPL-3",
    "depends": [
        "payment",
        "account",
        "sale",
        "contacts",
    ],
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "data": [
        # Security
        "security/ir.model.access.csv",

        # Views required by provider data
        "views/payment_asaas_novo_templates.xml",

        # Data
        "data/payment_provider_data.xml",
        "data/ir_cron_data.xml",

        # Remaining views
        "views/payment_provider_views.xml",
        "views/payment_asaas_charge_views.xml",
        "views/payment_asaas_subscription_views.xml",
        "views/payment_asaas_invoice_views.xml",
        "views/payment_asaas_notification_views.xml",
        "views/payment_asaas_payment_link_views.xml",
        "views/account_move_views.xml",
        "views/res_partner_views.xml",
        "views/payment_asaas_menus.xml",
        
        # Wizards
        "wizard/payment_asaas_refund_wizard_views.xml",
        "wizard/payment_asaas_charge_wizard_views.xml",
        "wizard/payment_asaas_subscription_wizard_views.xml",
        "wizard/payment_asaas_subscription_card_wizard_views.xml",
        "wizard/payment_asaas_invoice_wizard_views.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "payment_asaas_novo/static/src/**/*",
        ],
    },
    "images": ["static/description/icon.png"],
    "installable": True,
    "application": True,
    "auto_install": False,
}
