# -*- coding: utf-8 -*-
"""Régua de recall vira rotina (`trigger_mode='cron'`): deixa de disparar a
cada consulta finalizada.

Upgrade clínico, tarefa T6 (achado A3, contrato §3.10). A regra
`rule_recall_tratamento` nasceu como evento "finalizada"
(`data/rule_demo_data.xml`) e ativa: o paciente recebia "faz tempo que não
nos vemos" minutos depois de sair da consulta. O registro é `noupdate`,
então o `-u` não o corrige — esta migração corrige:

* `trigger_mode = 'cron'` e `trigger_estado = NULL`: só a rotina semanal
  `_cron_recall_planos` a usa; a mudança de estado da consulta, nunca;
* mensagens dessa regra ainda NA FILA (enfileiradas pelo defeito, na
  finalização) passam a "cancelado": sem isso o despacho as mandaria logo
  depois do upgrade. Não se apaga nada — se a consulta ficar mesmo parada,
  a rotina devolve a mensagem à fila com o texto atual.

O que já foi enviado fica como está (histórico). Idempotente.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        SELECT res_id FROM ir_model_data
         WHERE module = 'gz_clinica_whatsapp'
           AND name = 'rule_recall_tratamento'
           AND model = 'gz.clinica.whatsapp.rule'
    """)
    linha = cr.fetchone()
    if not linha:
        return
    regra_id = linha[0]
    cr.execute("""
        UPDATE gz_clinica_whatsapp_rule
           SET trigger_mode = 'cron', trigger_estado = NULL
         WHERE id = %s
    """, (regra_id,))
    cr.execute("""
        UPDATE gz_clinica_whatsapp_message
           SET state = 'cancelled',
               skip_reason = 'Recall enfileirado na finalização da consulta '
                             '(régua corrigida para rotina no upgrade)'
         WHERE rule_id = %s AND state = 'queued'
    """, (regra_id,))
    _logger.info(
        "gz_clinica_whatsapp 19.0.1.20.0: régua de recall (id %s) em modo "
        "rotina; %s mensagem(ns) na fila cancelada(s)", regra_id, cr.rowcount)
