# -*- coding: utf-8 -*-
"""Obra 2811 (F2.3, conselho ODO-2/ODO-B1): as atividades ABERTAS dos alertas financeiros
(`gz.alerta`) passam do tipo genérico "To-Do" para o tipo próprio "Alerta financeiro"
(`gz_automation.mail_activity_type_alerta_financeiro`), e saem da mistura com as tarefas do
gestor do convênio. Não muda quem recebe.

São do alerta: as atividades "To-Do" no próprio `gz.alerta` (o despacho sem registro de origem e o
escalonamento) e as "To-Do" no registro de origem do alerta (`res_model`/`res_id` do alerta) com o
resumo que o despacho grava (o título, até 80 caracteres). Só as abertas (`active`). Idempotente:
rodar de novo não acha mais nada no tipo antigo. Loga a contagem. Reversível."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def trocar_tipo(env):
    """Troca o tipo das abertas e devolve (no alerta, no registro de origem)."""
    todo = env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
    novo = env.ref("gz_automation.mail_activity_type_alerta_financeiro")
    if not todo:
        return 0, 0
    env.flush_all()
    env.cr.execute("""
        SELECT a.id, a.res_model = 'gz.alerta'
          FROM mail_activity a
         WHERE a.activity_type_id = %s AND a.active
           AND (a.res_model = 'gz.alerta'
                OR EXISTS (SELECT 1 FROM gz_alerta g
                            WHERE g.res_model = a.res_model AND g.res_id = a.res_id
                              AND left(g.titulo, 80) = a.summary))
    """, (todo.id,))
    linhas = env.cr.fetchall()
    no_alerta = sum(1 for _id, proprio in linhas if proprio)
    if linhas:
        env["mail.activity"].sudo().browse([i for i, _p in linhas]).write(
            {"activity_type_id": novo.id})
    return no_alerta, len(linhas) - no_alerta


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    no_alerta, na_origem = trocar_tipo(env)
    _logger.info("gz_automation (obra 2811, F2.3): %s atividade(s) aberta(s) de alerta passaram de "
                 "\"To-Do\" para \"Alerta financeiro\" (%s no próprio alerta, %s no registro de "
                 "origem).", no_alerta + na_origem, no_alerta, na_origem)
