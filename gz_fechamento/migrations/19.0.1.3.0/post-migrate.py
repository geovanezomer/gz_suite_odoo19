# -*- coding: utf-8 -*-
"""Preenche o campo ``competencia`` nos fechamentos existentes."""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    from odoo import api, SUPERUSER_ID
    env = api.Environment(cr, SUPERUSER_ID, {})
    registros = env["gz.fechamento.mes"].sudo().search([])
    if registros:
        registros.modified(["ano", "mes"])
        registros.flush_recordset(["competencia"])
        _logger.info(
            "GZ fechamento: competência recomposta em %s registro(s).",
            len(registros))
