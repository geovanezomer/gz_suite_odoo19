# -*- coding: utf-8 -*-
{
    "name": "GZ Rastreamento (Meta, Google, Clarity)",
    "version": "19.0.1.3.1",
    "category": "Website",
    "summary": "Pixel e API de Conversões do Meta com deduplicação, Google Tag "
               "Manager e GA4 (Consent Mode v2), Microsoft Clarity, correspondência "
               "avançada e origem de cada lead e venda — configurado em um só lugar.",
    "description": """
Rastreamento de marketing para o site, feito para medir certo:

* Cada conversão nasce UMA vez, com um event_id, e vai ao Pixel, à API de
  Conversões do Meta e ao dataLayer do GTM — o Meta junta navegador e
  servidor e conta uma vez só.
* Eventos com os dados REAIS do Odoo (valor, itens, número do pedido), e a
  compra disparada pelo pagamento aprovado (Pix e boleto pagos depois
  também contam).
* Correspondência avançada (e-mail, telefone e nome, criptografados).
* Consentimento pela barra de cookies nativa + Google Consent Mode v2.
* Origem de cada lead e pedido: UTMs, cliques do Meta e do Google, página
  de entrada, primeiro e último contato.
* Envio pelo servidor em fila, com novas tentativas e registro.

Os eventos da loja, dos eventos e do CRM vêm em módulos-ponte que se
instalam sozinhos quando esses aplicativos existem.
""",
    "author": "GZ Consultoria",
    "license": "LGPL-3",
    "depends": ["website", "utm"],
    "external_dependencies": {"python": ["requests"]},
    "data": [
        "security/ir.model.access.csv",
        "data/ir_cron.xml",
        "views/templates.xml",
        "views/res_config_settings_views.xml",
        "views/gz_tracking_event_views.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "gz_tracking/static/src/js/gz_tracking.js",
        ],
    },
    "installable": True,
    "application": False,
}
