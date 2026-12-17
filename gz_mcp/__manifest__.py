# -*- coding: utf-8 -*-
##############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Technologies (odoo@cybrosys.com)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################
{
    'name': 'GZ | MCP',
    'version': '19.0.54.4.3',
    'category': 'Productivity/AI',
    'summary': 'MCP Manager, MCP Connector, Odoo MCP, Odoo Claude Connector, Claude Odoo, MCP Odoo, AI Odoo Connector, AI Odoo',
    'description': """
A turnkey solution for connecting AI assistants (Claude Desktop, Cursor, etc.)or Odoo's internal AI features 
to your business data.

Key Features:
- Unified Provider & Model Management
- Advanced Tool Framework (@ai_tool)
- Full MCP Server Implementation
- AI-Ready Messaging (mail.message extension)
- User Consent Injection for sensitive tools
- AI Hub Dashboard & Tool Logging
""",
    'author': 'Cybrosys Techno Solutions',
    'company': 'Cybrosys Techno Solutions',
    'maintainer': 'Cybrosys Techno Solutions',
    'website': 'https://www.cybrosys.com',
    # gz_base traz o mixin gz.extensivel — isolamento nos pontos de
    # extensão. É módulo só de infraestrutura, depende apenas de 'base'.
    'depends': ['gz_base', 'base', 'mail', 'web', 'account',
                'gz_emissao_notas_focus', 'gz_fechamento', 'gz_automation',
                'gz_financeiro_br'],
    'data': [
        # Segurança: grupos, ACL, record rules — nessa ordem.
        'security/res_groups.xml',
        'security/gz_alcada_groups.xml',
        'security/ir.model.access.csv',
        "security/gz_company_rules.xml",
        'security/gz_multicompany_rules.xml',
        # Dados de base do servidor MCP.
        'data/default_ai_providers.xml',
        'data/default_ai_tools.xml',
        'data/default_ai_resources.xml',
        # Ferramentas de domínio: dependem de ai.tool existir.
        'data/gz_ai_tools.xml',
        'data/gz_acessos_tools.xml',
        'data/gz_conciliacao_nova_tools.xml',
        'data/gz_conciliacao_linhas_tools.xml',
        'data/gz_esteira_fornecedor_tools.xml',
        'data/gz_rh_tools.xml',
        'data/gz_mcp_cobranca_tools.xml',
        'data/gz_nfe_cron.xml',
        'data/gz_ciencia_cron.xml',
        'data/gz_esteira_cron.xml',
        # Contador de rate limit: modelo novo, cron de limpeza.
        'data/gz_rate_limit_cron.xml',
        'data/gz_log_expurgo_cron.xml',
        'views/gz_codigo_servico_views.xml',

        'views/gz_esteira_fornecedor_views.xml',
        'views/gz_conta_lote_views.xml',
        'data/gz_codigo_servico_data.xml',
        'wizards/fetch_model_wizard_views.xml',
        'wizards/generate_mcp_key_views.xml',
        'wizards/test_tool_wizard_views.xml',
        'views/ai_provider_views.xml',
        'views/ai_model_views.xml',
        'views/ai_tool_views.xml',
        'views/ai_tool_access_views.xml',
        # Herdada: vem DEPOIS da view que estende. No mesmo
        # módulo o Odoo não reordena, e inherit_id para xmlid
        # ainda não carregado derruba a instalação.
        'views/ai_tool_access_gz_views.xml',
        'views/ai_resource_views.xml',
        'views/ai_session_views.xml',
        'views/ai_tool_log_views.xml',
        'views/ai_consent_views.xml',
        'views/ai_bot_channel_views.xml',
        'views/res_config_settings_views.xml',
        'views/ai_hub_dashboard_views.xml',

        # Views da importação fiscal.
        'views/gz_nfe_import_views.xml',
        'views/res_company_recepcao_views.xml',
        'views/gz_analitica_ponte_views.xml',
        'views/gz_nfe_recebida_views.xml',
        'views/gz_conciliacao_memoria_views.xml',
        'views/gz_conta_memoria_views.xml',
        'views/gz_alcada_views.xml',
        # Menus por último: referenciam as ações acima.
        'views/menus.xml',
        # DEPOIS de menus.xml: o menuitem daqui tem parent
        # mcp_gateway_menu_ops, definido lá. A ordem anterior era a do
        # manifesto do odoo_mcp_manager, onde bot_conversation vinha
        # antes — e funcionava porque naquele módulo o menus.xml
        # carregava primeiro. Ao refazer a lista na consolidação, a
        # ordem relativa se perdeu.
        'views/bot_conversation_views.xml',
        'views/gz_nfe_recebida_menus.xml',
        'data/default_ai_tool_access.xml',
        'data/gz_menus_hook.xml',
    ],

    # AUDITORIA DA SUÍTE (07/09/2026): este bloco declarava cinco
    # arquivos de front-end que NÃO EXISTEM — confirmado depois de
    # reunir as pastas `static` de toda a suíte: a do gz_mcp não
    # aparece em lugar nenhum, nem local nem no servidor.
    #
    # Dois deles importavam. O widget `ai_json_editor` estava EM USO
    # no wizard de gerar chave: o navegador procurava um widget que
    # não existe. O `mcp_dashboard` não tem ação apontando para ele —
    # declaração morta desde sempre.
    #
    # Removidos em vez de recriados: inventar front-end para um painel
    # que nenhum menu abre seria construir para o inventário. Se o
    # painel voltar, os arquivos entram junto com a ação que os usa.
    'assets': {
        'web.assets_backend': [
            # Painel do MCP Gateway. O ir.actions.client de
            # views/ai_hub_dashboard_views.xml usa a tag
            # "mcp_gateway_dashboard", e quem registra essa tag no
            # registry de actions e o mcp_dashboard.js. Sem estes tres
            # arquivos no bundle o menu Dashboard levanta
            # KeyNotFoundError ao abrir.
            'gz_mcp/static/src/scss/mcp_dashboard.scss',
            'gz_mcp/static/src/js/mcp_dashboard.js',
            'gz_mcp/static/src/xml/mcp_dashboard.xml',
        ],
    },
    'external_dependencies': {
        'python': ['pydantic', 'mcp', 'jinja2', 'requests'],
    },
    'images': ['static/description/banner.jpg'],
    'license': 'LGPL-3',
    'installable': True,
    'application': True,
    'auto_install': False,
}
