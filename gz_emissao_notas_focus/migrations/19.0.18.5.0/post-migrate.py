# -*- coding: utf-8 -*-
"""Corrige o CST gravado das classificações (auditoria de 28/09/2026).

O campo tinha "000" como padrão: as classificações cadastradas sem CST
ficaram com 000 — inclusive a 200029 (saúde humana, CST 200). O CST é, pela
tabela oficial, os três primeiros dígitos do código.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        UPDATE gz_classificacao_tributaria
           SET cst = substr(codigo, 1, 3)
         WHERE codigo ~ '^[0-9]{6}$' AND coalesce(cst, '') <> substr(codigo, 1, 3)
    """)
    _logger.info("GZ fiscal: CST corrigido em %s classificação(ões).", cr.rowcount)
