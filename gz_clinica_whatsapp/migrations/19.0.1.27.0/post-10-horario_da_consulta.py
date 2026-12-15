# -*- coding: utf-8 -*-
"""BUG-05 (Q15): a mensagem da fila guarda o horário da consulta a que se refere.

As mensagens que já existem recebem o horário ATUAL da consulta — é o que a fila sabia até aqui (a
chave era regra × consulta). Quem remarcar daqui em diante ganha o lembrete do horário novo.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE gz_clinica_whatsapp_message m
           SET gz_data_hora_consulta = c.data_hora
          FROM gz_clinica_consulta c
         WHERE c.id = m.consulta_id AND m.gz_data_hora_consulta IS NULL""")
    _logger.info("gz_clinica_whatsapp: %d mensagem(ns) da fila com o horário da consulta.",
                 cr.rowcount)
