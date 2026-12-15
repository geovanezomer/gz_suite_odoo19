# -*- coding: utf-8 -*-
"""A régua de cobrança do RH virou fonte de evento do gz_automation.

O cron e os parâmetros da régua própria ficariam órfãos no banco: o
cron chamaria um método que não existe mais (erro no log todo dia) e
os parâmetros confundiriam quem fosse procurar a configuração.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        DELETE FROM ir_cron
        WHERE id IN (
            SELECT res_id FROM ir_model_data
            WHERE module = 'gz_rh_clts_pjs'
              AND name = 'cron_gz_pj_cobranca'
              AND model = 'ir.cron')
    """)
    cr.execute("""
        DELETE FROM ir_model_data
        WHERE module = 'gz_rh_clts_pjs'
          AND name = 'cron_gz_pj_cobranca'
    """)

    cr.execute("""
        DELETE FROM ir_config_parameter
        WHERE key IN (
            'gz_rh.pj_cobranca_ativo',
            'gz_rh.pj_cobranca_canal',
            'gz_rh.pj_cobranca_dias_lembrete',
            'gz_rh.pj_cobranca_dias_atividade',
            'gz_rh.pj_cobranca_template')
    """)
    # O cron saiu; alguém tem de assumir o trabalho dele. Sem esta
    # semente, o upgrade REMOVE a cobrança de nota e não coloca nada
    # no lugar: ninguém mais é cobrado, em silêncio, e o operador não
    # tem como adivinhar que precisa criar três réguas à mão.
    from odoo import api, SUPERUSER_ID
    from odoo.addons.gz_rh_clts_pjs.hooks import (
        gz_semear_reguas_rh)
    env = api.Environment(cr, SUPERUSER_ID, {})
    gz_semear_reguas_rh(env)

    _logger.info(
        "gz_rh_clts_pjs: régua de cobrança migrada para gz_automation "
        "— cron e parâmetros próprios removidos, réguas semeadas "
        "(DESLIGADAS).")
