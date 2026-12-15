# -*- coding: utf-8 -*-
"""Família pelo vínculo, fatura pela linha e conferência da UC (22/09/2026).

Três ajustes de DADOS que acompanham as mudanças de código:

1. **Procedimento → fatura.** A fatura passou a ser da LINHA. As linhas
   já cobradas recebem a fatura da consulta; sem isto, toda linha antiga
   apareceria como "falta faturar".
2. **Conferência da UC.** A fórmula de pessoas cobradas mudou (preço do
   dependente; dependente incluído não acusa "a mais"). O campo é
   armazenado e não se recalcula sozinho na atualização.
3. **Pagador.** Consultas ainda NÃO faturadas cujo pagador é o próprio
   paciente passam a apontar o titular do vínculo. Escolha manual da
   recepção (pagador diferente do paciente) não é tocada, nem consulta
   já faturada.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        UPDATE gz_clinica_consulta_procedimento p
           SET fatura_id = c.fatura_id
          FROM gz_clinica_consulta c
          JOIN account_move m ON m.id = c.fatura_id
         WHERE p.consulta_id = c.id
           AND p.fatura_id IS NULL
           AND COALESCE(p.valor_associado, 0) <> 0
           AND m.state <> 'cancel'
    """)
    _logger.info("gz_clinica 19.0.72.0.0: %s procedimento(s) ligados à "
                 "fatura da consulta.", cr.rowcount)

    env = api.Environment(cr, SUPERUSER_ID, {})

    ucs = env["gz.clinica.uc"].search([])
    env.add_to_compute(ucs._fields["conferencia"], ucs)
    env.add_to_compute(ucs._fields["pessoas_esperadas"], ucs)
    env.add_to_compute(ucs._fields["pessoas_cadastradas"], ucs)

    Consulta = env["gz.clinica.consulta"]
    finalizadas = Consulta.search([("estado", "=", "finalizada")])
    env.add_to_compute(Consulta._fields["gz_fatura_pendente"], finalizadas)

    sem_fatura = Consulta.search([("fatura_id", "=", False)]).filtered(
        lambda c: c.faturar_para_id == c.paciente_id)
    env.add_to_compute(Consulta._fields["faturar_para_id"], sem_fatura)
    env.flush_all()
    _logger.info("gz_clinica 19.0.72.0.0: %s UC(s) e %s consulta(s) "
                 "recalculadas.", len(ucs), len(sem_fatura))
