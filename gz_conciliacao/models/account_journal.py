# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    gzc_csv_mapeamento = fields.Json(
        string='CSV import mapping',
        copy=False,
        help="Column mapping saved by the last CSV import of this journal "
             "(date, description, amount or debit/credit, document, date format, decimal).",
    )

    def action_gzc_conciliar(self):
        """Open the reconciliation workspace filtered on this journal."""
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id('gz_conciliacao.conciliar')
        action['params'] = {
            'journal_ids': [self.id],
            'company_ids': [self.company_id.id],
        }
        action['context'] = {
            'default_journal_id': self.id,
            'gzc_journal_ids': [self.id],
        }
        return action
