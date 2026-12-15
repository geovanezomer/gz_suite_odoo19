# -*- coding: utf-8 -*-
{
    'name': 'GZ Bank Reconciliation',
    'version': '19.0.1.0.17',
    'category': 'Accounting/Accounting',
    'summary': 'Bank reconciliation workspace for Odoo 19 Community',
    'description': """
GZ Bank Reconciliation
======================

Bank statement reconciliation for Odoo 19 Community: suggestion engine,
statement import (OFX/CSV), learning from decisions and an OWL workspace.

Standalone: depends only on ``account``, ``mail`` and ``web``. Integration
with other modules (gz_financeiro_br, gz_mcp, base_accounting_kit) lives in
auto_install bridge modules, never here.
""",
    'author': 'Convsul',
    'license': 'LGPL-3',
    'depends': ['account', 'mail', 'web'],
    'data': [
        'security/gzc_security.xml',
        'security/ir.model.access.csv',
        'security/gzc_rules.xml',
        'data/gzc_cron.xml',
        'data/gzc_cron_reconstruir.xml',
        'data/gzc_cron_importacao.xml',
        'data/gzc_cron_sugerir.xml',
        'data/gzc_cron_disjuntor.xml',
        'data/gzc_cron_automaticas.xml',
        'views/gzc_decisao_views.xml',
        'views/gzc_importacao_views.xml',
        'views/gzc_padrao_views.xml',
        'views/gzc_par_empresa_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
        'views/account_reconcile_model_views.xml',
        'report/gzc_relatorio_conciliacao.xml',
        'views/gzc_relatorio_views.xml',
        'views/account_journal_dashboard_views.xml',
    ],
    'demo': [
        'demo/gzc_demo.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'gz_conciliacao/static/src/conciliar/**/*',
        ],
        'web.assets_unit_tests': [
            # Top level only: T12 tours go to static/tests/tours/ (web.assets_tests).
            'gz_conciliacao/static/tests/*.js',
        ],
        'web.assets_tests': [
            'gz_conciliacao/static/tests/tours/*.js',
        ],
    },
    'images': ['static/description/tela_1_fila_pronto.png'],
    'post_init_hook': 'post_init_hook',
    'application': False,
    'installable': True,
}
