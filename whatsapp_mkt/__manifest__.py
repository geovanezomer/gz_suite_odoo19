{
    'name': 'Whats MKT',
    'version': '19.0.7.16.0',
    'summary': 'Disparador de mensagens em massa via WhatsApp (Evolution API ou Meta Cloud API)',
    'author': 'Geovane Zomer',
    'category': 'Marketing',
    'license': 'LGPL-3',
    'description': """
Whats MKT — Marketing via WhatsApp
===================================

Disparador de mensagens em massa via WhatsApp, no estilo do
Email Marketing nativo do Odoo, com:

- Campanhas com destinatários por contato ou por grupo de WhatsApp
- Suporte a anexos (imagem, vídeo, áudio, documento) de verdade
- Agendamento de envio e intervalo anti-bloqueio configurável
- Acompanhamento de entrega por destinatário (enviado/entregue/lido/falha)
- Dois provedores de envio, intercambiáveis: Evolution API
  (self-hosted) ou Meta Cloud API (oficial)
- Gestão de grupos de WhatsApp com espelhamento no Discuss
  (responder mensagens direto pelo Odoo)
- Camada de envio reaproveitável por outros módulos, para
  mensagens unitárias/transacionais (ex: lembretes de cobrança)
- Templates de mensagem reutilizáveis entre campanhas
- Listas de destinatários reutilizáveis (importação por texto,
  arquivo TXT, grupo de WhatsApp ou inscritos de um Evento)
- Rastreamento de cliques em links dentro das mensagens
- Sequências de mensagens automáticas (drip campaign) por
  tag, entrada em grupo, ou inscrição manual
- Tags de lead para segmentação
""",
    'depends': [
        'base',
        'mail',
        'contacts',
        'event',
        'sale',
        'account',
        'crm',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/wl_multicompany_rules.xml',
        # Views e actions primeiro (menus referenciam as actions)
        'views/wl_dashboard_views.xml',
        'views/wl_config_views.xml',
        'views/wl_consent_views.xml',
        'views/wl_message_template_views.xml',
        'views/wl_recipient_list_views.xml',
        'views/wl_campaign_views.xml',
        'views/wl_link_tracking_views.xml',
        'views/wl_sequence_views.xml',
        'views/wl_group_views.xml',
        'views/wl_group_pool_views.xml',
        'views/wl_crm_lead_views.xml',
        'views/wl_lead_views.xml',
        'views/wl_report_views.xml',
        'wizards/wl_broadcast_wizard_views.xml',
        'wizards/wl_crm_send_wizard_views.xml',
        'wizards/wl_qrcode_wizard_views.xml',
        'wizards/wl_group_fetch_wizard_views.xml',
        # Menus depois das views (todas as actions já existem)
        'views/menus.xml',
        # Dados: cron por último
        'data/cron_jobs.xml',
        'data/wl_sequence_cron.xml',
        # FW1: o modo de envio nasce restrito (só grava se a chave não existe)
        'data/modo_envio.xml',
    ],
    'installable': True,
    'application': True,
    'auto_install': False,
}
