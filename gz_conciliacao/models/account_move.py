# -*- coding: utf-8 -*-
from odoo import api, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    @api.ondelete(at_uninstall=False)
    def _gzc_unlink_sem_decisao(self):
        """CONC12 (BUG-5): deleting the journal entry of a bank line deletes the line by cascade
        (``account.bank.statement.line.move_id`` is ``ondelete='cascade'``) without calling the
        line's own hook — reset to draft + delete would orphan its decisions. Same refusal."""
        (self.statement_line_ids | self.statement_line_id)._gzc_exigir_sem_decisao()
