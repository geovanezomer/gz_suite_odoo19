# -*- coding: utf-8 -*-
"""Obra 2811 (F2.1, conselho ENG-3/ODO-1): as tarefas do gestor ABERTAS do ciclo do contrato
passam do tipo genérico "To-Do" (`mail.mail_activity_data_todo`) para o tipo da caixa "Para o
gestor" (`gz_clinica.mail_activity_type_gestao_contratos`).

Só as abertas (`active`), só as do tipo "To-Do", só as dos assuntos do ciclo (o `summary` que o
código grava — multa antiga, transferência, troca de cooperativa, falecimento, família do falecido,
aditivo, dependente de mais de um titular, UC com mais de um titular). As concluídas ficam como
estão (histórico). Idempotente: rodar de novo não acha mais nada no tipo antigo. Loga a contagem
por assunto. Reversível (o tipo é só um campo da atividade)."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

#: o resumo exato de cada tarefa do gestor do ciclo do contrato (as constantes do código)
RESUMOS = (
    "Conferir a transferência de titularidade",                          # vinculo_transferencia
    "Avisar a cooperativa: conta de luz no nome do novo titular",        # vinculo_transferencia
    "Avisar a cooperativa antiga: a família mudou de cooperativa",       # vinculo_troca_convenio
    "Confirmar falecimento",                                              # paciente_eventos
    "Falecimento não confirmado: as mensagens voltaram",                  # paciente_eventos
    "Transferir ou cancelar sem multa",                                   # vinculo_confirmacao
    "Chame para o Atualizar contato",                                     # aditivo
    "Dependente de mais de um titular: resolver",                         # vinculo_mudar_titular
    "UC com mais de um titular: resolver",                                # vinculo_uc_titular
)
#: o resumo com o nome da pessoa no fim (vinculo_multa_aberta)
PREFIXOS = ("Conferir a multa do contrato anterior de ",)
MODELOS = ("res.partner", "gz.clinica.transferencia")


def trocar_tipo(env):
    """Troca o tipo das abertas e devolve {resumo: quantas}."""
    todo = env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
    gestor = env.ref("gz_clinica.mail_activity_type_gestao_contratos")
    if not todo:
        return {}
    Atividade = env["mail.activity"].sudo().with_context(active_test=True)
    assunto = [("summary", "in", list(RESUMOS))]
    for prefixo in PREFIXOS:
        assunto = ["|"] + assunto + [("summary", "=like", prefixo.replace("%", "\\%") + "%")]
    atividades = Atividade.search([
        ("activity_type_id", "=", todo.id), ("res_model", "in", list(MODELOS))] + assunto)
    contagem = {}
    for atividade in atividades:
        chave = next((p.strip() for p in PREFIXOS if atividade.summary.startswith(p)),
                     atividade.summary)
        contagem[chave] = contagem.get(chave, 0) + 1
    if atividades:
        atividades.write({"activity_type_id": gestor.id})
    return contagem


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    contagem = trocar_tipo(env)
    _logger.info("gz_clinica (obra 2811, F2.1): %s tarefa(s) aberta(s) do gestor passaram de "
                 "\"To-Do\" para \"Gestão de contratos\"%s", sum(contagem.values()),
                 (": " + "; ".join("%s: %s" % item for item in sorted(contagem.items())))
                 if contagem else ".")
