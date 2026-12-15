# -*- coding: utf-8 -*-
"""Confirmação dada pelo portal passa para o selo único (gz_confirmada).

Tarefa A1 do upgrade clínico (12/10/2026; decisões D11/D12, §3.10).

`gz_confirmada_paciente` (Boolean, `portal_autonomia.py` da v83) sai do
modelo: a confirmação é UMA, `gz_confirmada` + `gz_confirmada_canal` +
`gz_confirmada_em` (`consulta_confirmacao.py`, T6). Esta post leva os
valores por SQL — o ORM já não conhece o campo antigo.

**Por que dá para ler a coluna aqui (ordem do Odoo 19, conferida no
fonte):** a post de cada módulo roda dentro do laço de carga
(`odoo/modules/loading.py:230`, `migrate_module(package, 'post')`). A
coluna do campo removido só cai no FIM da carga, quando
`ir.model.data._process_end` (`loading.py:523` →
`addons/base/models/ir_model.py:2657`) apaga o `ir.model.fields` órfão e o
`unlink` dele derruba a coluna (`ir_model.py:1027` → `_drop_column`,
`:879-895`). Nada no meio apaga a coluna: `_check_removed_columns`
(`loading.py:518`) só registra no log. Por isso basta post — sem pre.

Regras:

* só onde o paciente confirmou no portal (`gz_confirmada_paciente`);
* onde o selo está vazio ou só "aguardando resposta": a resposta do
  paciente vale mais que o pedido sem resposta;
* "avisou que não vem" e "confirmada" de outro canal ficam como estão
  (não dá para saber qual veio depois) — a contagem vai para o log;
* `gz_confirmada_em` = data da nota "Presença confirmada pelo paciente"
  que o portal da v83 deixava no histórico da consulta; sem ela, o
  `write_date` da consulta.

Idempotente: sem a coluna (instalação nova, ou já migrado) não faz nada.
O portão C3.08/C3.09 de `checagens_migracao.sql` confere a contagem e a
ausência da coluna depois do `-u`.
"""
import logging

from odoo.tools.sql import column_exists

_logger = logging.getLogger(__name__)

#: Texto da nota que o portal da v83 postava ao confirmar
#: (`gz_portal_confirmar_presenca`, `portal_autonomia.py:415` da v83).
NOTA_PORTAL = "%Presença confirmada pelo paciente%"


def migrate(cr, version):
    if not version:
        return
    if not column_exists(cr, "gz_clinica_consulta", "gz_confirmada_paciente"):
        _logger.info("A1 post-50: coluna gz_confirmada_paciente ausente; "
                     "nada a migrar.")
        return

    cr.execute("""
        UPDATE gz_clinica_consulta c
           SET gz_confirmada = 'confirmada',
               gz_confirmada_canal = 'portal',
               gz_confirmada_em = COALESCE(
                   (SELECT max(m.date)
                      FROM mail_message m
                     WHERE m.model = 'gz.clinica.consulta'
                       AND m.res_id = c.id
                       AND m.body LIKE %s),
                   c.write_date)
         WHERE c.gz_confirmada_paciente IS TRUE
           AND (c.gz_confirmada IS NULL OR c.gz_confirmada = 'aguardando')
    """, [NOTA_PORTAL])
    migradas = cr.rowcount

    cr.execute("""
        SELECT count(*) FILTER (WHERE gz_confirmada = 'desmarcou'),
               count(*) FILTER (WHERE gz_confirmada = 'confirmada'
                                  AND gz_confirmada_canal IS DISTINCT FROM 'portal')
          FROM gz_clinica_consulta
         WHERE gz_confirmada_paciente IS TRUE
    """)
    desmarcou, outro_canal = cr.fetchone()
    _logger.info(
        "A1 post-50: %s confirmação(ões) do portal levadas ao selo único "
        "(gz_confirmada='confirmada', canal portal). Mantidas como estavam: "
        "%s com 'avisou que não vem', %s já confirmadas por outro canal.",
        migradas, desmarcou, outro_canal)
