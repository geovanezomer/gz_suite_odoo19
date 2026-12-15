# -*- coding: utf-8 -*-
"""19.0.7.0.0 — FIN-4 (decisão do dono Q5, 11/11/2026): fechar a competência passa a gravar a trava
global (`fiscalyear_lock_date`). Os meses fechados antes desta versão só travaram venda/compra: aqui,
para cada empresa, a trava global vai até o fim do último mês fechado. Empresa com extrato não
conciliado no período fica sem ela (o Odoo recusa) e a competência ganha uma nota do que fazer.
Resultado por empresa no log. Backup antes do -u (procedimento de sempre).
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    saida = env["gz.fechamento.mes"]._gz_travar_fechados_existentes()
    _logger.info("gz_fechamento 19.0.7.0.0 (FIN-4): trava global dos meses já fechados: %s", saida)
