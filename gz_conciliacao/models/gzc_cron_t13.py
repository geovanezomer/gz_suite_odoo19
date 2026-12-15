# -*- coding: utf-8 -*-
"""Scheduled jobs of T13 (decisao_admin §2.8 items 3 and 5): thin methods calling the services.

* ``gzc_disjuntor_diario`` → ``res.company._cron_gzc_disjuntor_diario`` →
  ``services.auditoria.atualizar_disjuntores``;
* ``gzc_aplicar_automaticas`` → ``gzc.lote._cron_gzc_aplicar_automaticas`` →
  ``services.automaticas.aplicar_automaticas`` per company (triggered after each
  ``gzc_sugerir_pendentes`` run, see ``services/automaticas.py``).

The services are imported inside the methods: ``models/`` loads before ``services/``.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


class ResCompanyCronT13(models.Model):
    _inherit = 'res.company'

    @api.model
    def _cron_gzc_disjuntor_diario(self):
        from ..services import auditoria
        estados = auditoria.atualizar_disjuntores(self.env)
        _logger.info("gzc_disjuntor_diario: %s companies, %s tripped", len(estados),
                     sum(1 for ativo in estados.values() if ativo))
        return estados


class GzcLoteCronT13(models.Model):
    _inherit = 'gzc.lote'

    @api.model
    def _cron_gzc_aplicar_automaticas(self):
        from ..services import automaticas
        Cron = self.env['ir.cron']
        resumo = {}
        for company in automaticas.empresas_com_candidatas(self.env):
            while True:
                res = automaticas.aplicar_automaticas(self.env, company)
                feitas = len(res['feitas'])
                resumo[company.id] = resumo.get(company.id, 0) + feitas
                tempo = Cron._commit_progress(feitas, remaining=res['restantes'])
                if not res['restantes'] or not feitas or tempo <= 0:
                    break
        return resumo
