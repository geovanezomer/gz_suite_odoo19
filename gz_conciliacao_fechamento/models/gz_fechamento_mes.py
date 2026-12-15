# -*- coding: utf-8 -*-
"""The "Complete" queue of the reconciliation in the month-end checklist (CONC12).

Owner of the rule and of the texts: ``gz_conciliacao`` (``services/versoes.
verificacao_fechamento``). Owner of the checklist: ``gz_fechamento``. This bridge only joins
them, isolated by ``_gz_contribuir``: if the check fails, the checklist loses this item and
keeps the others.
"""
from odoo import models

from odoo.addons.gz_conciliacao.services import versoes


class GzFechamentoMes(models.Model):
    _inherit = 'gz.fechamento.mes'

    def _gz_verificacoes(self):
        """Adds the reconciled lines still to complete (product/partner) of the month."""
        verificacoes = super()._gz_verificacoes()
        self.ensure_one()
        return self._gz_contribuir(
            verificacoes, self._gz_verificacoes_conciliacao,
            descricao="linhas conciliadas sem produto ou parceiro (gz_conciliacao_fechamento)")

    def _gz_verificacoes_conciliacao(self):
        self.ensure_one()
        inicio, fim = self._gz_periodo()
        company = self.company_id
        env = self.with_company(company).env
        return [versoes.verificacao_fechamento(env, company, inicio, fim)]
