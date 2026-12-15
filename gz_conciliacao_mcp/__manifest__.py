# -*- coding: utf-8 -*-
{
    'name': 'GZ Bank Reconciliation - MCP bridge',
    'version': '19.0.1.0.3',
    'category': 'Accounting/Accounting',
    'summary': 'MCP reconciliation tools of gz_mcp answered by gz_conciliacao (gzc.api)',
    'description': """
GZ Bank Reconciliation - MCP bridge
===================================

Installed automatically when both ``gz_conciliacao`` and ``gz_mcp`` are present.

``gz_mcp`` is only the gateway: its bank reconciliation tools (``fila_conciliacao``,
``aceitar_verdes``, ``conciliar_aplicar``, ``ofx_importar``, ``extrato_lancar`` ...)
keep their ``ai.tool`` records, names and answer format, but their methods are
overridden here by thin adapters that call ``gzc.api`` — the single door of the
reconciliation engine. No new ``ai.tool`` record; the old engine of ``gz_mcp`` is
never called by these tools.
""",
    'author': 'Convsul',
    'license': 'LGPL-3',
    'depends': ['gz_conciliacao', 'gz_mcp'],
    'data': [],
    'auto_install': True,
    'application': False,
    'installable': True,
}
