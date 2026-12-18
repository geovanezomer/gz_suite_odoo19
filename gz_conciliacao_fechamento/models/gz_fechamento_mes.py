# -*- coding: utf-8 -*-
"""The "Complete" queue of the reconciliation in the month-end checklist (CONC12).

Owner of the rule and of the texts: ``gz_conciliacao`` (``services/versoes.
verificacao_fechamento`` and ``verificacao_fechamento_falhou``). Owner of the checklist:
``gz_fechamento``. This bridge only joins them.

Owner's decision of 15/12: FAIL-CLOSED. If the check fails, the item is not dropped (as the
generic ``_gz_contribuir`` would do): it comes back as "could not be checked", blocking when
the company enabled the policy, informative otherwise. The failure is logged.
"""
import logging

from odoo import models

from odoo.addons.gz_conciliacao.services import versoes

_logger = logging.getLogger(__name__)


class GzFechamentoMes(models.Model):
    _inherit = 'gz.fechamento.mes'

    def _gz_verificacoes(self):
        """Adds the reconciled lines still to complete (product/partner) of the month."""
        verificacoes = super()._gz_verificacoes()
        self.ensure_one()
        return verificacoes + self._gz_verificacoes_conciliacao()

    def _gz_verificacoes_conciliacao(self):
        self.ensure_one()
        inicio, fim = self._gz_periodo()
        company = self.company_id
        env = self.with_company(company).env
        try:
            with env.cr.savepoint():
                return [versoes.verificacao_fechamento(env, company, inicio, fim)]
        except Exception:  # noqa: BLE001 — fail-closed: any failure becomes a blocking item
            _logger.warning("gz_conciliacao_fechamento: the Complete queue check failed for "
                            "%s %s..%s", company.display_name, inicio, fim, exc_info=True)
            return [versoes.verificacao_fechamento_falhou(env, company)]
