# -*- coding: utf-8 -*-
"""FIX-6 (pacote 0811p): refaz a apuração dos dias vizinhos a feriado.

Até a 19.0.36.11.0 o feriado (gravado em UTC) invadia o dia seguinte: previsto
zero e extra a 100%. Os campos da apuração são gravados (`store=True`), então a
correção do código não chega sozinha aos dias já apurados. Recalcula só os dias
ABERTOS (sem fechamento ou com fechamento aberto); fechamento fechado não muda.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    dias = env["gz.ponto.dia"]._gz_recalcular_feriados_abertos()
    _logger.info("gz_rh_clts_pjs 19.0.36.12.0: %s dia(s) aberto(s) do ponto "
                 "recalculado(s) no fuso (FIX-6).", len(dias))
