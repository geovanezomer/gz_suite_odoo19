# -*- coding: utf-8 -*-
"""ASO sem validade recebe a validade pela regra da tela (26/09/2026).

Antes a validade so era sugerida no formulario: ASO criado por importacao,
MCP ou rotina ficou sem validade, nunca vence, e o alerta de periodico
vencido (NR-7) nao dispara. Demissional continua sem validade. Idempotente:
so toca quem esta sem.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Aso = env.get("gz.rh.aso")
    if Aso is None:
        return
    sem = Aso.with_context(active_test=False).search([
        ("validade", "=", False), ("data", "!=", False),
        ("tipo", "!=", "demissional")])
    if sem:
        sem._onchange_validade_sugerida()
        _logger.info("GZ RH: validade calculada em %s ASO(s) sem validade.",
                     len(sem))
