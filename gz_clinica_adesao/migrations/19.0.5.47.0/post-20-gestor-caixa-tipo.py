# -*- coding: utf-8 -*-
"""Obra 2811 (F2.1, ENG-3/ODO-1): as tarefas ABERTAS dos registros para o gestor (`GES/`) que
nasceram no tipo "A fazer" passam ao tipo "Gestão de contratos" (`TIPO_GESTOR`) e entram na caixa
"Para o gestor". Só o tipo muda (quem recebe, prazo, resumo e nota ficam). As feitas (arquivadas)
não mudam: são o histórico do "Respondido em". Idempotente: só pega as do tipo antigo."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    novo = env.ref("gz_clinica.mail_activity_type_gestao_contratos", raise_if_not_found=False)
    antigo = env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
    if not novo or not antigo:
        _logger.warning("GZ autoatendimento (2811 F2.1): tipo de atividade ausente; nada feito.")
        return
    abertas = env["mail.activity"].search([
        ("res_model", "=", "gz.clinica.registro.gestor"),
        ("activity_type_id", "=", antigo.id)])
    if abertas:
        abertas.write({"activity_type_id": novo.id})
    _logger.info("GZ autoatendimento (2811 F2.1): %s tarefa(s) aberta(s) de registro para o "
                 "gestor passaram ao tipo 'Gestão de contratos' (ids: %s).",
                 len(abertas), abertas.ids)
