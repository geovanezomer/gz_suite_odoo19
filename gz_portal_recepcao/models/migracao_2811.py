# -*- coding: utf-8 -*-
"""Obra 2811 (F2.1, conselho ENG-3) — a rotina da migração do balcão: as tarefas do GESTOR que o
`gz_portal_recepcao` agenda passam do tipo genérico ("A fazer", `mail.mail_activity_data_todo`)
para o tipo da caixa "Para o gestor" (`TIPO_GESTOR`). O código novo já agenda no tipo novo; aqui
só as que estão ABERTAS (`active`) e foram criadas antes, reconhecidas pelo modelo e pelo início
do resumo, que é fixo no código:

* a multa do cancelamento (`saida.py`, `_gz_rc_multa_avisar_gestor`) e o aditivo com e-mail da obra
  0811 (`migracao_0811.py`), no termo (`gz.contrato`);
* a desistência ou o pedido de cancelamento (`desistencia.py`), no registro;
* a conferência semanal dos papéis (`o4b_papel.py`), no contato da unidade;
* o "Não fui eu" (`acoes.py`), no pedido.

Uso único, pelo `migrations/<versão>/post-tipo_gestor.py` (e pelo teste). Idempotente: só troca o
que ainda está no tipo antigo. SQL de uma coluna (sem tracking, sem e-mail de atribuição). Não
apaga nada; a atividade feita (arquivada) fica como estava. Não é modelo.
"""
import logging

from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR

_logger = logging.getLogger(__name__)

#: (modelo, início do resumo) — os resumos como o código os escreve (o `%` do SQL no lugar do
#: que varia)
ASSUNTOS_DO_GESTOR = (
    ("gz.contrato", "Conferir a multa do cancelamento %"),
    ("gz.contrato", "Aditivo %: chame o titular para o Atualizar contato"),
    ("gz.recepcao.desistencia", "Desistência nos 7 dias — %"),
    ("gz.recepcao.desistencia", "Pedido de cancelamento — %"),
    ("res.partner", "Conferir os papéis anexados nesta semana (%"),
    ("gz.clinica.adesao", "\"Não fui eu\": pedido % bloqueado pela recepção"),
)


def tarefas_para_o_gestor(env):
    """Troca o tipo das atividades abertas dos assuntos do gestor; devolve quantas por assunto
    ({(modelo, resumo): n}) e loga o total."""
    antigo = env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
    novo = env.ref(TIPO_GESTOR, raise_if_not_found=False)
    if not antigo or not novo:
        _logger.warning("obra 2811 (F2.1): tipo de atividade ausente (%s ou %s) — nada trocado",
                        "mail.mail_activity_data_todo", TIPO_GESTOR)
        return {}
    # o SQL lê o banco: o que o ORM ainda tem só no cache (uma atividade recém-arquivada) desce antes
    env.flush_all()
    trocadas = {}
    for modelo, resumo in ASSUNTOS_DO_GESTOR:
        env.cr.execute("""
            UPDATE mail_activity SET activity_type_id = %s
             WHERE activity_type_id = %s AND active AND res_model = %s AND summary LIKE %s""",
                       (novo.id, antigo.id, modelo, resumo))
        trocadas[(modelo, resumo)] = env.cr.rowcount
    env["mail.activity"].invalidate_model(["activity_type_id"])
    _logger.info("obra 2811 (F2.1): %s tarefa(s) aberta(s) do gestor passaram ao tipo \"Gestão de "
                 "contratos\" — %s", sum(trocadas.values()),
                 "; ".join("%s %s: %s" % (m, r, n) for (m, r), n in trocadas.items()))
    return trocadas
