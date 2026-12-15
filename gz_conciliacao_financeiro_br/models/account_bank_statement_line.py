# -*- coding: utf-8 -*-
import logging

from odoo import api, models

from ._redirecionar import acao_conciliar

_logger = logging.getLogger(__name__)


class AccountBankStatementLine(models.Model):
    """Old engine entry points of gz_financeiro_br become no-ops (V-A switch-over).

    The code stays in gz_financeiro_br until the V-B clean-up; only the
    behaviour is switched off here. Each no-op logs one line with ids only.
    """
    _inherit = 'account.bank.statement.line'

    def gz_calcular_sugestao(self):
        _logger.info("gz_calcular_sugestao disabled by gz_conciliacao (lines %s)", self.ids)
        return True

    @api.model
    def _cron_gz_marcar_resolucoes(self, limite=500):
        _logger.info("_cron_gz_marcar_resolucoes disabled by gz_conciliacao")
        return True

    def action_gz_aceitar_todas_verdes(self):
        _logger.info("action_gz_aceitar_todas_verdes disabled by gz_conciliacao (lines %s)",
                     self.ids)
        return acao_conciliar(self.env)

    def _gz_abrir_transferencia(self):
        """A transfer started from a statement line goes to the workspace's Transfer tab."""
        self.ensure_one()
        return acao_conciliar(self.env, linha=self, aba='transferir')
