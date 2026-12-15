# -*- coding: utf-8 -*-
"""Remove a constraint de unicidade do repasse — decisão de 06/09/2026.

O modelo permite mais de um lançamento PJ no mesmo mês (profissional
que atende em mais de uma empresa, ou emite duas notas). A constraint
foi tirada do Python, mas o Odoo NÃO dropa índice de constraint
removida: ele fica no banco e continua recusando.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        ALTER TABLE gz_repasse
        DROP CONSTRAINT IF EXISTS gz_repasse_competencia_unica
    """)
    # O Odoo registra as constraints em ir_model_constraint; sem
    # limpar aqui, um upgrade futuro tenta recriar.
    cr.execute("""
        DELETE FROM ir_model_constraint
         WHERE name = 'gz_repasse_competencia_unica'
    """)
    _logger.info("GZ repasse: constraint de competência única removida.")
