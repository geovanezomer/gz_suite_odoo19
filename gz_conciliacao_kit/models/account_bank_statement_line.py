# -*- coding: utf-8 -*-
"""Neutralise the automatic reconciliation of ``base_accounting_kit``.

The kit reconciles statement lines on its own (``_auto_reconcile``), called
by its scheduled action (``_cron_auto_reconcile``) and by the "Auto-Reconcile"
list button (``action_auto_reconcile``). With ``gz_conciliacao`` installed the
only engine allowed to reconcile is the GZ one (decision U1).

``_cron_auto_reconcile`` is also overridden by ``gz_financeiro_br`` *without*
calling ``super()``; depending on the module load order that override may sit
above this one in the MRO. That is why the cause is cut at ``_auto_reconcile``
(overridden by nobody else): whatever ``_cron_auto_reconcile`` wins, it ends up
here and reconciles nothing.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


class AccountBankStatementLine(models.Model):
    _inherit = 'account.bank.statement.line'

    @api.model
    def _cron_auto_reconcile(self):
        """No-op: reconciliation belongs to gz_conciliacao."""
        _logger.info(
            "gz_conciliacao_kit: kit auto-reconcile cron skipped (uid=%s companies=%s)",
            self.env.uid, self.env.companies.ids)
        return True

    def _auto_reconcile(self):
        """No-op: returns the empty recordset of reconciled lines."""
        if self:
            _logger.info(
                "gz_conciliacao_kit: kit auto-reconcile skipped (line ids=%s)",
                self.ids[:20])
        return self.browse()
