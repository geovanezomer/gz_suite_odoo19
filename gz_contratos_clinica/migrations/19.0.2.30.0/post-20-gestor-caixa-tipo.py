# -*- coding: utf-8 -*-
"""Obra 2811 (F2.1, ENG-3/ODO-1): as tarefas ABERTAS dos termos ("Assinatura vencida" e "Contrato
assinado: efeito pendente", de `gz_contratos`) que nasceram no tipo "A fazer" passam ao tipo
"Gestão de contratos" (`TIPO_GESTOR`, o gancho `gz.contrato._gz_tipo_atividade` desta ponte) e
entram na caixa "Para o gestor". Só o tipo muda. Idempotente: só pega as do tipo antigo, com
esses dois resumos (as outras atividades do termo não são do gestor)."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

RESUMOS = ("Assinatura vencida", "Contrato assinado: efeito pendente")


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    novo = env.ref("gz_clinica.mail_activity_type_gestao_contratos", raise_if_not_found=False)
    antigo = env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
    if not novo or not antigo:
        _logger.warning("GZ Termos (2811 F2.1): tipo de atividade ausente; nada feito.")
        return
    abertas = env["mail.activity"].search([
        ("res_model", "=", "gz.contrato"), ("activity_type_id", "=", antigo.id),
        ("summary", "in", list(RESUMOS))])
    if abertas:
        abertas.write({"activity_type_id": novo.id})
    _logger.info("GZ Termos (2811 F2.1): %s tarefa(s) aberta(s) de termo passaram ao tipo "
                 "'Gestão de contratos' (ids: %s).", len(abertas), abertas.ids)
