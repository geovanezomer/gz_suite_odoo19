# -*- coding: utf-8 -*-
"""Acerta o dado existente para as constraints novas desta sessão.

**Por que uma migração e não um script para o usuário rodar.**

As duas constraints abaixo são Python — não rodam no upgrade, só ao
salvar. Isso significa que a atualização passa limpa e o problema
aparece depois, na primeira vez que alguém edita o registro. É o pior
formato de defeito: sem rastro do que o causou.

Rodar aqui, uma vez, com o motivo registrado no log.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    # ── 1. Um odontograma VIGENTE por paciente ──────────────────────
    #
    # `gz_vigente` nasce True para todos. Quem tinha N odontogramas
    # (o modelo era um por consulta) passaria a ter N vigentes, e a
    # constraint recusaria o primeiro salvamento de qualquer um deles.
    #
    # O mais recente por data fica vigente; os outros viram histórico —
    # que é exatamente o que a decisão de 30/08/2026 descreve: "um
    # odontograma por paciente, atualizado", com os anteriores
    # preservados como registro clínico.
    cr.execute("""
        UPDATE gz_clinica_odontograma o
           SET gz_vigente = FALSE
         WHERE gz_vigente IS TRUE
           AND EXISTS (
               SELECT 1 FROM gz_clinica_odontograma m
                WHERE m.paciente_id = o.paciente_id
                  AND m.id <> o.id
                  AND (m.data > o.data
                       OR (m.data = o.data AND m.id > o.id))
           )
    """)
    if cr.rowcount:
        _logger.info(
            "GZ migração: %s odontograma(s) passaram a histórico — "
            "o mais recente de cada paciente continua vigente.",
            cr.rowcount)

    # ── 2. Linha executada precisa de consulta ──────────────────────
    #
    # `_check_consulta_na_execucao` recusa `executado=True` sem
    # `consulta_execucao_id`. Linhas antigas nesse estado ficariam
    # impossíveis de reeditar.
    #
    # Herdam a consulta do PRÓPRIO plano quando ela existe — é a mesma
    # consulta em que a avaliação foi feita, que é o que a regra pede.
    cr.execute("""
        UPDATE gz_clinica_plano_tratamento_linha l
           SET consulta_execucao_id = p.consulta_id
          FROM gz_clinica_plano_tratamento p
         WHERE l.plano_id = p.id
           AND l.executado IS TRUE
           AND l.consulta_execucao_id IS NULL
           AND p.consulta_id IS NOT NULL
    """)
    if cr.rowcount:
        _logger.info(
            "GZ migração: %s linha(s) executada(s) herdaram a consulta "
            "do plano.", cr.rowcount)

    # As que sobram não têm de onde herdar. Voltam a NÃO executadas,
    # com aviso: marcar executado sem consulta era o comportamento
    # antigo, e mantê-las travaria a edição sem explicação.
    cr.execute("""
        UPDATE gz_clinica_plano_tratamento_linha
           SET executado = FALSE
         WHERE executado IS TRUE
           AND consulta_execucao_id IS NULL
    """)
    if cr.rowcount:
        _logger.warning(
            "GZ migração: %s linha(s) estavam executadas sem consulta "
            "vinculada e voltaram a pendente. Marque-as de novo "
            "informando o atendimento — é nele que a cobrança nasce.",
            cr.rowcount)
