# -*- coding: utf-8 -*-
"""Marca as notas existentes como NF-e de produtos.

O campo ``tipo_documento`` nasce com default 'nfe', mas o default do Odoo
só vale para registros novos — as notas já gravadas ficariam com NULL, e
sumiriam de qualquer filtro por tipo.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE gz_nfe_recebida
           SET tipo_documento = 'nfe'
         WHERE tipo_documento IS NULL
    """)
    _logger.info(
        'GZ NF-e: %s nota(s) existente(s) marcada(s) como produtos.',
        cr.rowcount)
