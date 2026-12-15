# -*- coding: utf-8 -*-
{
    'name': 'GZ Bank Reconciliation - Month-end closing bridge',
    'version': '19.0.1.1.0',
    'category': 'Accounting/Accounting',
    'summary': 'The month-end checklist counts the reconciled lines still to complete',
    'description': """
GZ Bank Reconciliation - Month-end closing bridge
=================================================

Installed automatically when both ``gz_conciliacao`` and ``gz_fechamento`` are present
(CONC12, 15/12/2026). It adds one item to the month-end checklist
(``gz.fechamento.mes._gz_verificacoes``): reconciled bank lines of the month whose nature line
lacks the catalogue product or the partner (the "Complete" tab of the Reconcile screen).

The item blocks the closing only when the company enabled "Close the month only with the
Complete queue empty" (``res.company.gzc_completar_para_fechar``). The rule and the texts live
in ``gz_conciliacao`` (``services/versoes.verificacao_fechamento``); this bridge only plugs it
in. Fail-closed (owner's decision 15/12): if the check fails, the item comes back as "could not
be checked", blocking when the policy is on.
""",
    'author': 'Convsul',
    'license': 'LGPL-3',
    'depends': ['gz_conciliacao', 'gz_fechamento'],
    'data': [],
    'auto_install': True,
    'application': False,
    'installable': True,
}
