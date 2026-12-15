# -*- coding: utf-8 -*-
"""Espelho neutro: eventos de calendário sem paciente, privados e ligados à consulta (T7).

Até a versão 83 a cópia da consulta no Calendário levava o paciente como
participante, o nome dele no título ("<código> - <paciente>") e na
descrição, e não sabia de que filial era. Esta pós-migração passa cada
consulta com evento pelo MESMO sincronizador do dia a dia
(`gz.clinica.consulta._gz_sincronizar_espelho`, `models/consulta_espelho.py`),
em lotes, com o contexto `CTX_ESPELHO`:

* preenche `gz_consulta_id` e `gz_company_id` no evento;
* regrava neutro: "<tipo de agendamento> · <código>", descrição vazia,
  local = sala, `privacy='private'`, `show_as='busy'`;
* troca o paciente pelo profissional (organizador e único participante,
  aceito). Remover participante não manda e-mail (`calendar_event.py:
  1045-1049`; `calendar_attendee.py:78-88` só desinscreve);
* arquiva a cópia de consulta cancelada;
* profissional sem usuário: cópia arquivada, neutra e sem participantes
  (não é apagada — o histórico de vínculo fica).

`no_calendar_sync`: nada vai ao Google DURANTE o `-u` (`google_sync.py:36`).
As cópias já enviadas ficam com `need_sync=True` e a rotina do Google
(12 em 12 horas, ou ao abrir o Calendário) reenvia neutras — com a ponte
`gz_clinica_google` instalada no mesmo deploy, "Ocupado".

A FK `calendar_event_id` (`cascade` → `set null`) não precisa de script: o
registry a recria no `-u` (`odoo/orm/registry.py:966-968`).
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

LOTE = 500


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {"no_calendar_sync": True})
    cr.execute("""
        SELECT c.id
          FROM gz_clinica_consulta c
          JOIN calendar_event e ON e.id = c.calendar_event_id
         ORDER BY c.id
    """)
    ids = [linha[0] for linha in cr.fetchall()]
    Consulta = env["gz.clinica.consulta"]
    for inicio in range(0, len(ids), LOTE):
        Consulta.browse(ids[inicio:inicio + LOTE])._gz_sincronizar_espelho()
        env.flush_all()
        env.invalidate_all()
    cr.execute("""
        SELECT count(*) FILTER (WHERE e.active),
               count(*) FILTER (WHERE NOT e.active)
          FROM calendar_event e
         WHERE e.gz_consulta_id IS NOT NULL
    """)
    ativos, arquivados = cr.fetchone()
    _logger.info(
        "post-70-espelho: %s consulta(s) com cópia no Calendário regravada(s) "
        "neutra(s); %s cópia(s) ativa(s), %s arquivada(s) (cancelada ou "
        "profissional sem usuário)", len(ids), ativos, arquivados)
