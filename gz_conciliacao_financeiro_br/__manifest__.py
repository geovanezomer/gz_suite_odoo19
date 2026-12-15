# -*- coding: utf-8 -*-
{
    'name': 'GZ Bank Reconciliation - Financeiro BR bridge',
    'version': '19.0.1.0.2',
    'category': 'Accounting/Accounting',
    'summary': 'Switches gz_financeiro_br over to the gz_conciliacao workspace',
    'description': """
Bridge between gz_conciliacao and gz_financeiro_br (decisao_admin §2.1, T14)
============================================================================

Installed automatically when both modules are present. It is the "V-A"
switch-over: the new reconciliation workspace becomes the only visible one,
nothing of the old suite is deleted.

* ``post_init_hook``: copies the old reconciliation data (FITID, imported
  files, postponements, unposted mass classifications, decisions) into the
  ``gzc.*`` models and fields; idempotent (running it twice copies nothing
  new). Records the counts in ``gz_conciliacao.migracao_ok``.
* Old menus hidden, old actions redirected to the new workspace, old engine
  entry points turned into no-ops, old reconciliation crons deactivated.
* "Transfers to review": old group transfers and draft statement entries
  left with two bank lines by defect D-9, listed for the Manager (read only).

Behaviour of gz_financeiro_br is changed only by inheritance.
""",
    'author': 'Convsul',
    'license': 'LGPL-3',
    'depends': ['gz_conciliacao', 'gz_financeiro_br'],
    'data': [
        'security/ir.model.access.csv',
        'security/gzcfb_rules.xml',
        'views/menus_antigos.xml',
        'views/gzc_revisar_transferencia_views.xml',
        'data/crons_antigos.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'gz_conciliacao_financeiro_br/static/src/painel/painel_patch.xml',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'uninstall_hook': 'uninstall_hook',
    'auto_install': True,
    'application': False,
    'installable': True,
}
