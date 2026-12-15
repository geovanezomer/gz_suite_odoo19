# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "GZ Addons - WhatsApp & Personalização",
    "summary": "Links de conversa no WhatsApp em faturas/pedidos, "
               "personalização da marca e personalizações configuráveis da "
               "página de eventos.",
    "version": "19.0.22.4.0",
    "category": "Productivity",
    "license": "AGPL-3",
    "author": "GZ Consultoria",
    "website": "https://www.gzconsultoria.com.br",
    "depends": [
        # `agent` no res.partner vem daqui. Sem a dependencia, o
        # `_gz_sincronizar_agente` estoura com AttributeError no dia em
        # que alguem instalar o gz_addons sem a OCA.
        "commission_oca",
        "gz_base",
        "sale",
        "account",
        "website",
        "sale_management",
        "base_setup",
        "web",
        # portal e mail: os templates de debranding herdam
        # portal.portal_record_sidebar e mail.mail_notification_layout.
        # Sem declarar, o inherit_id não resolve e a carga falha com
        # "External ID not found" — o mesmo erro que já nos custou duas
        # rodadas nesta revisão.
        "portal",
        "mail",
        "event",
        "website_event",
        "website_sale",
        "event_sale",
        "l10n_br",
        # 'hr': documentação e vínculo de RH, absorvidos do
        # gz_rh_documentos na etapa 5 da consolidação. Este módulo já
        # depende de 13 outros; hr é leve e o kit é sempre instalado
        # completo.
        "hr",
    ],
    "data": [
        "views/res_partner_profissional_views.xml",
        "security/gz_impersonate_security.xml",
        "security/gz_identidade_security.xml",
        "security/ir.model.access.csv",
        # Catálogo padrão de tipos de documento (noupdate) e o cron que
        # reavalia a validade — sem ele o status congela, ver o docstring
        # de _cron_gz_recomputar_validade.
        "data/gz_tipo_documento_data.xml",
        "data/gz_documento_cron.xml",
        # ── Absorvidos do gz_rh_documentos (etapa 5) ─────────────────
        # Segurança antes dos dados; tipos de contrato antes do cron que
        # os consome; a view por último, como as demais.
        "security/gz_rh_security.xml",
        "data/gz_contract_type_data.xml",
        "data/gz_tipo_documento_rh_data.xml",
        "data/gz_rh_cron.xml",
        "views/hr_employee_views.xml",
        "views/res_config_settings_views.xml",
        "views/res_config_settings_branding_views.xml",
        "views/res_config_settings_events_views.xml",
        "views/res_company_views.xml",
        "views/res_partner_views.xml",
        # Esconde IE/IM/SUFRAMA em pessoa física. Herda a view do
        # l10n_br, que por isso é dependência declarada abaixo.
        "views/res_partner_pf_views.xml",
        "views/res_partner_cnpj_views.xml",
        "wizards/gz_cnpj_confirmacao_views.xml",
        # Gestão de documentos do contato. Os arquivos existiam desde a
        # 19.0.1.x mas não constavam desta lista nem do models/__init__.py,
        # então o Odoo nunca carregou nada disso. Ativados na 19.0.6.0.0.
        "views/gz_tipo_documento_views.xml",
        "views/res_partner_documentos_views.xml",
        # Duplicados: o form antes da tela de Configurações, que tem o
        # botão de auditoria apontando para a ação declarada no primeiro.
        "views/res_partner_duplicados_views.xml",
        "views/res_config_settings_duplicados_views.xml",
        "views/account_move_views.xml",
        "views/sale_order_views.xml",
        "views/selection_message_views.xml",
        "views/mail_form_views.xml",
        "views/website_views.xml",
        "views/website_templates.xml",
        "views/login_templates.xml",
        # Debranding: um arquivo por camada. Separar do login deixa claro
        # o que cada um alcança, e permite desabilitar um sem o outro.
        "views/debranding_templates.xml",
        "views/layout_notificacao.xml",
        "views/event_event_views.xml",
        "views/event_sidebar_roll_views.xml",
        "views/gz_checkout_views.xml",
        "views/gz_event_registration_fields.xml",
        "wizards/whatsapp_send_message_views.xml",
        "wizards/portal_share_views.xml",
        "wizards/message_mail_composer_form_views.xml",
            "views/gz_impersonate_views.xml",
        "views/gz_impersonate_faixa.xml",
    ],
    "assets": {
        # A faixa de personificação aparece nos DOIS: o administrador
        # personifica para ver o portal (frontend) e para ver a fila
        # (backend). Registrar só num deixaria a faixa sem estilo
        # justamente onde ele mais fica.
        "web.assets_backend": [
            "gz_addons/static/src/scss/gz_impersonate.scss",
            "gz_addons/static/src/js/gz_identidade.js",
            # Form UX — incorporado de `baha_form_ux` (LGPL-3).
            # As variáveis vêm primeiro: os outros dois arquivos as
            # usam, e o Odoo compila o bundle na ordem declarada.
            "gz_addons/static/src/form_ux/scss/form_ux.variables.scss",
            "gz_addons/static/src/form_ux/scss/form_ux_controls.scss",
            "gz_addons/static/src/form_ux/scss/form_ux_layout.scss",
            "gz_addons/static/src/form_ux/js/gz_form_ux_toggle.js",
            "gz_addons/static/src/form_ux/js/invalid_fields_notification.js",
            # Os dois widgets NÃO dependem da configuração: só agem
            # onde alguém escreve widget="gz_color_swatch" ou
            # "gz_range" na view. Campo que não os pede não
            # muda, então gatilho de liga/desliga seria inútil aqui.
            "gz_addons/static/src/form_ux/widgets/color_swatch/color_swatch_field.js",
            "gz_addons/static/src/form_ux/widgets/color_swatch/color_swatch_field.scss",
            "gz_addons/static/src/form_ux/widgets/color_swatch/color_swatch_field.xml",
            "gz_addons/static/src/form_ux/widgets/range_slider/range_slider_field.js",
            "gz_addons/static/src/form_ux/widgets/range_slider/range_slider_field.scss",
            "gz_addons/static/src/form_ux/widgets/range_slider/range_slider_field.xml",
        ],
        "web.assets_frontend": [
            "gz_addons/static/src/scss/gz_impersonate.scss",
            "gz_addons/static/src/scss/event_sidebar_roll.scss",
        ],
    },
    # requests já vem com o Odoo, mas declarar torna a falha explícita
    # numa instalação enxuta em vez de virar ImportError na primeira
    # consulta de CNPJ.
    # Dias úteis: o cálculo é o do gz_base (11/11/2026), sem workalendar.
    "external_dependencies": {"python": ["requests"]},
    "installable": True,
    "application": True,
    "auto_install": False,
}
