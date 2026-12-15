# -*- coding: utf-8 -*-
"""Canal das consultas anteriores ao upgrade: vazio (não informado).

Upgrade clínico, tarefa T3 (12/10/2026). A origem da marcação (`gz_canal`)
nasce agora, com padrão pela porta de entrada. Para o passado não há como
saber: nenhum registro dizia se a consulta veio da recepção, do portal ou
do telefone, e chutar "recepção" faria o relatório por canal mentir sobre
todo o histórico. Fica vazio — "não informado" — por honestidade.

Sem esta passada o histórico mentiria: ao criar a coluna nova, o Odoo 19
preenche as linhas existentes com o PADRÃO do campo
(`Field.update_db_notnull` → `BaseModel._init_column`,
`odoo/orm/fields.py:1156-1159` e `odoo/orm/models.py:3143-3166`), e o
padrão rodado pelo superusuário é "recepção". Conferido na base de
referência v83: as 88 consultas da semente nasceram "recepção" e voltaram a
vazio aqui. Todas as consultas que existem no momento da migração são
anteriores ao upgrade.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE gz_clinica_consulta
           SET gz_canal = NULL
         WHERE gz_canal IS NOT NULL
    """)
    _logger.info(
        "gz_clinica post-11 (canal do histórico): %s consulta(s) antiga(s) "
        "com a origem limpa para \"não informado\".", cr.rowcount)
