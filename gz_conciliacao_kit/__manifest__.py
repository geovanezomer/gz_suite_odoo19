# -*- coding: utf-8 -*-
{
    'name': 'GZ Bank Reconciliation - Accounting Kit bridge',
    'version': '19.0.1.0.1',
    'category': 'Accounting/Accounting',
    'summary': 'Single entry point for bank reconciliation when base_accounting_kit is installed',
    'description': """
GZ Bank Reconciliation - Accounting Kit bridge
==============================================

Installed automatically when both ``gz_conciliacao`` and
``base_accounting_kit`` are present. It keeps one single entry point for
bank reconciliation (the ``gz_conciliacao.conciliar`` workspace):

* ``account.journal.action_open_reconcile`` (kit) opens the GZ workspace
  for bank and cash journals;
* the kit's "N to Reconcile" and "Import" buttons on the journal dashboard,
  its "Add a Transaction" quick create and its "Auto-Reconcile" list button
  are hidden by view inheritance;
* the kit's automatic reconciliation (cron and ``_auto_reconcile``) becomes
  a no-op and its scheduled action is deactivated on install (and restored
  on uninstall if it was active before).

``base_accounting_kit`` itself is never modified: everything is inheritance.
""",
    'author': 'Convsul',
    'license': 'LGPL-3',
    'depends': ['gz_conciliacao', 'base_accounting_kit'],
    'data': [
        'views/account_journal_views.xml',
        'views/account_bank_statement_line_views.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'uninstall_hook': 'uninstall_hook',
    'auto_install': True,
    'application': False,
    'installable': True,
}
