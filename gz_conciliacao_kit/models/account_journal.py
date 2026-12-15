# -*- coding: utf-8 -*-
from odoo import models


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    def action_open_reconcile(self):
        """U1: the kit's reconciliation entry point opens the GZ workspace.

        ``base_accounting_kit`` (models/account_journal.py) opens its own
        statement-line kanban for bank/cash journals. With the bridge there is
        a single place to reconcile, so bank/cash journals are redirected to
        ``gz_conciliacao.conciliar``. Other journal types keep the kit
        behaviour (open receivable/payable items), which is not bank
        reconciliation.
        """
        self.ensure_one()
        if self.type in ('bank', 'cash'):
            return self.action_gzc_conciliar()
        return super().action_open_reconcile()
