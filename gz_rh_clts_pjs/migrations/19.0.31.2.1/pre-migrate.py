# -*- coding: utf-8 -*-
"""Encerra o registro do `gz_repasse_pj`, eliminado do disco.

O QUE ACONTECEU
===============
O módulo foi removido em 07/09 — suas funções passaram para o
`gz_rh_clts_pjs`. Os arquivos saíram do disco, mas a linha em
`ir_module_module` ficou, com estado `installed`.

O Odoo avisa a cada carregamento:

    Some modules have inconsistent states, some dependencies may be
    missing: ['gz_repasse_pj']

É AVISO, não erro — o sistema funciona. Mas aviso permanente é pior
que aviso nenhum: quem lê o log aprende a passar por cima, e no dia em
que houver um aviso de verdade ele estará no meio do ruído.

Marcamos como `uninstalled` em vez de APAGAR a linha: apagar faria o
Odoo perder o rastro dos dados que aquele módulo criou, e há repasses
em produção que nasceram dele. `uninstalled` silencia o aviso e
preserva a história.

É a MESMA classe de defeito de outros três casos desta semana — campo,
view e migrações removidos do disco cujos registros ficaram no banco.
O `tar` não apaga do disco e o `-u` não apaga do banco: toda remoção
precisa de limpeza explícita.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE ir_module_module
           SET state = 'uninstalled'
         WHERE name = 'gz_repasse_pj'
           AND state IN ('installed', 'to upgrade', 'to install')
    """)
    if cr.rowcount:
        _logger.info(
            "GZ RH: módulo 'gz_repasse_pj' marcado como desinstalado — "
            "eliminado do disco em 07/09, o registro seguia gerando "
            "aviso de estado inconsistente a cada carregamento.")
