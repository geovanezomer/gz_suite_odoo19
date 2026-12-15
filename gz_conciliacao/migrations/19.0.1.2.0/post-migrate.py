# -*- coding: utf-8 -*-
"""19.0.1.2.0: every decision keeps a copy of its bank line (date, amount, description).

Owner's decision of 15/12/2026: a Reconciliation Manager may undo an import whose lines were
reconciled and undone; the trail must still say which line each decision was about. New
decisions get the copy on create (``gzc.decisao.create``); this fills the older ones.
"""


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE gzc_decisao d
           SET linha_data = m.date,
               linha_historico = l.payment_ref,
               valor = COALESCE(d.valor, l.amount)
          FROM account_bank_statement_line l
          JOIN account_move m ON m.id = l.move_id
         WHERE d.statement_line_id = l.id
           AND d.linha_data IS NULL
    """)
