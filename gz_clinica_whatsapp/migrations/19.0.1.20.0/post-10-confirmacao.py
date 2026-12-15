# -*- coding: utf-8 -*-
"""`wl_confirmacao` passa para o selo único de confirmação (`gz_confirmada`).

Upgrade clínico, tarefa T6 (decisão D12, contrato §3.10). O campo
`wl_confirmacao` saiu do modelo; a coluna ainda existe neste ponto: o Odoo
só a derruba no fim do carregamento (`ir.model.data._process_end` →
`ir.model.fields._drop_column`), depois de todos os `post-*`.

    pendente   -> aguardando
    confirmada -> confirmada
    recusada   -> desmarcou      (o paciente pediu para remarcar: não vem
                                  no horário marcado)

Canal "whatsapp" nos três: o pedido e a resposta vieram pelo WhatsApp.
`gz_confirmada_em` fica vazio — a hora da resposta não foi guardada, e
inventar uma (a última edição da consulta, por exemplo) mostraria uma
resposta numa hora em que ela não aconteceu.

Só onde `gz_confirmada` ainda está vazio: o que a régua da automação, o
app ou a API já gravaram no selo vale mais que o campo que ninguém lia.
Idempotente (rodar de novo não muda nada) e sem efeito numa base em que a
coluna já não existe.
"""
import logging

from odoo.tools.sql import column_exists

_logger = logging.getLogger(__name__)

MAPA = (("pendente", "aguardando"),
        ("confirmada", "confirmada"),
        ("recusada", "desmarcou"))


def migrate(cr, version):
    if not column_exists(cr, "gz_clinica_consulta", "wl_confirmacao"):
        return
    total = 0
    for antigo, novo in MAPA:
        cr.execute("""
            UPDATE gz_clinica_consulta
               SET gz_confirmada = %s,
                   gz_confirmada_canal = 'whatsapp'
             WHERE wl_confirmacao = %s
               AND gz_confirmada IS NULL
        """, (novo, antigo))
        total += cr.rowcount
    cr.execute("""
        SELECT count(*) FROM gz_clinica_consulta
         WHERE wl_confirmacao IN ('pendente', 'confirmada', 'recusada')
           AND gz_confirmada_canal IS DISTINCT FROM 'whatsapp'
    """)
    preservadas = cr.fetchone()[0]
    _logger.info(
        "gz_clinica_whatsapp 19.0.1.20.0: %s confirmação(ões) do WhatsApp "
        "levadas ao selo único; %s já tinham confirmação por outro canal e "
        "foram mantidas", total, preservadas)
