# -*- coding: utf-8 -*-
"""Janela de envio das réguas semeadas volta para 8h–20h, agora em hora local.

Upgrade clínico (achado A5 da régua). Até a 19.0.1.19.0 a janela era
comparada com a hora UTC, embora a ajuda dissesse "hora local"; por isso as
duas réguas semeadas `rule_lembrete_d1` e `rule_confirmacao_h2` nasceram com
11h–23h (= 8h–20h em Brasília). A 19.0.1.20.0 passou a comparar no fuso da
filial: mantidas em 11–23, essas mensagens sairiam até as 23h locais.

Só mexe nas duas réguas semeadas e só se ainda estiverem EXATAMENTE em
11–23 (valor de fábrica): janela ajustada à mão pela clínica fica como está.
Os registros são `noupdate`, por isso o `-u` não os corrige. Idempotente.
"""
import logging

_logger = logging.getLogger(__name__)

REGUAS_SEMEADAS = ("rule_lembrete_d1", "rule_confirmacao_h2")


def migrate(cr, version):
    cr.execute("""
        UPDATE gz_clinica_whatsapp_rule r
           SET send_window_start = 8.0, send_window_end = 20.0
          FROM ir_model_data d
         WHERE d.module = 'gz_clinica_whatsapp'
           AND d.model = 'gz.clinica.whatsapp.rule'
           AND d.name IN %s
           AND d.res_id = r.id
           AND r.send_window_start = 11.0
           AND r.send_window_end = 23.0
    """, (REGUAS_SEMEADAS,))
    _logger.info(
        "gz_clinica_whatsapp 19.0.1.20.0: %s régua(s) semeada(s) com janela "
        "11h-23h (UTC) passaram a 8h-20h (hora local)", cr.rowcount)
