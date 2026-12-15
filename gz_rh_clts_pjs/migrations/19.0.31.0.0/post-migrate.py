# -*- coding: utf-8 -*-
"""Renomeia o valor 'sem_nota' para 'ausente' no repasse.

O campo `gz_valor_status` é `store=True`: o valor antigo está GRAVADO
nas linhas existentes. Trocar só a definição do Selection deixaria os
registros antigos com um valor que não está mais na lista — e o Odoo
os mostra em branco, sem erro.

Badge que some sem avisar é pior que badge errado: o operador conclui
que aquela linha não tem status, quando na verdade ela tem o antigo.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE gz_repasse
           SET gz_valor_status = 'ausente'
         WHERE gz_valor_status = 'sem_nota'
    """)
    if cr.rowcount:
        _logger.info(
            "GZ RH: %s repasse(s) com status 'sem_nota' renomeado para "
            "'ausente' — mesmo conceito do holerite CLT.", cr.rowcount)
