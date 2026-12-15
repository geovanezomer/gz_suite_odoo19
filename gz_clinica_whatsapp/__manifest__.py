# -*- coding: utf-8 -*-
# Copyright (C) 2025 GZ Consultoria de Negócios & Investimentos
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
{
    "name": "GZ Clínica — WhatsApp",
    "version": "19.0.1.29.0",
    "category": "Healthcare",
    "summary": (
        "Lembretes, confirmações e mensagens automáticas de WhatsApp "
        "para consultas da clínica — ponte entre gz_clinica e "
        "whatsapp_mkt."
    ),
    "description": """
GZ Clínica — WhatsApp
=====================
Módulo-ponte que integra o fluxo de consultas do ``gz_clinica`` com o
disparador de WhatsApp do ``whatsapp_mkt`` (Whats MKT).

Recursos
--------
* Regras declarativas por transição de estado e/ou âncora temporal
  (ex: lembrete D-1 às 18h, confirmação H-2 com botões)
* Outbox centralizada — mensagens materializam como ``queued`` e são
  despachadas por cron, com retry, throttle e janela horária
* Cancelamento em cascata: remarcação ou cancelamento da consulta
  mata automaticamente as mensagens ainda não enviadas
* Opt-in por paciente (lembrete vs. clínico), respeitando o opt-out
  global do ``wl.consent``
* Kill switch e test mode no ``res.config.settings``
* Regras demo prontas: confirmação de agendamento e lembrete D-1

Consentimento e LGPD
--------------------
Dados de saúde são sensíveis (art. 11 da LGPD). O módulo aplica
minimização de conteúdo por design: nenhum placeholder de diagnóstico,
CID, prescrição ou resultado de exame existe — a mensagem avisa que
existe um documento, nunca envia o conteúdo.
""",
    "author": "GZ Consultoria de Negócios & Investimentos",
    "website": "https://gzx.com.br",
    "license": "LGPL-3",
    "depends": [
        "gz_clinica",
        "whatsapp_mkt",
    ],
    "data": [
        'security/gz_whatsapp_rules.xml',
        # Security
        "security/ir.model.access.csv",

        # Data
        "data/cron_data.xml",

        # Views
        "views/gz_whatsapp_rule_views.xml",
        "views/gz_whatsapp_message_views.xml",
        "views/res_partner_views.xml",
        "views/consulta_views.xml",
        "views/res_config_settings_views.xml",
        "views/menus.xml",

        # Demo (noupdate)
        "data/rule_demo_data.xml",
        "data/rule_preparo_data.xml",

        # Upgrade clínico (onda 0, 12/10/2026): contatos a fazer (R2).
        "data/contato_templates.xml",
        "views/contato_whatsapp_views.xml",
    ],
    "installable": True,
    "auto_install": True,
    "application": False,
}
