# -*- coding: utf-8 -*-
"""Chave de acesso na narração das NFS-e lançadas pela caixa de entrada.

A guarda de duplicidade (`account.move.gz_nfe_ja_lancada`) procura a
chave na `narration`. O wizard e o MCP sempre a gravaram; o
`gz.nfe.recebida._lancar_nfse` não — até 22/09/2026. Sem este
preenchimento, as faturas antigas continuariam invisíveis para a guarda,
e o mesmo XML importado de novo pelo botão da fatura passaria.

Só ACRESCENTA uma linha ao que já existe. Idempotente: não repete em
fatura que já contém a chave.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        UPDATE account_move m
           SET narration = COALESCE(m.narration, '')
                           || '<p>Chave: ' || r.chave || '</p>'
          FROM gz_nfe_recebida r
         WHERE r.move_id = m.id
           AND r.chave IS NOT NULL AND r.chave <> ''
           AND (m.narration IS NULL
                OR position(r.chave in m.narration) = 0)
    """)
    _logger.info("gz_mcp 19.0.52.2.0: chave gravada na narração de %s "
                 "fatura(s) lançada(s) pela caixa de entrada.", cr.rowcount)
