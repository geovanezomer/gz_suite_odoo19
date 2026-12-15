# -*- coding: utf-8 -*-
"""19.0.85.7.0 — O2B (obra 2011, onda 2): o elo da linhagem nas transferências ANTIGAS.

O evento "transferencia" ganhou `gz_titular_anterior_id` (quem era o titular antes): é por ele que as
trocas e a quarentena da família continuam contando depois da transferência (BUG-05). As
transferências feitas antes desta versão não o têm. Aqui, só por SQL e só onde não há dúvida:

* os eventos de uma mesma transferência têm o mesmo (titular novo, convênio, momento de gravação);
* o titular anterior é a pessoa do grupo (≠ do titular novo) cujo vínculo tem um evento de ADESÃO
  anterior à transferência (o novo e os irmãos eram dependentes: têm inclusão, não adesão);
* exatamente um candidato → grava; nenhum ou mais de um → não grava e conta no log.

Idempotente (só os eventos sem o elo); não apaga nada; o histórico continua imutável pelo ORM (o
UPDATE só preenche a coluna nova)."""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        SELECT titular_id, convenio_id, create_date, array_agg(id), array_agg(paciente_id),
               array_agg(vinculo_id)
          FROM gz_clinica_vinculo_evento
         WHERE tipo = 'transferencia' AND gz_titular_anterior_id IS NULL
           AND titular_id IS NOT NULL
         GROUP BY titular_id, convenio_id, create_date""")
    gravados = duvidosos = 0
    for titular, _convenio, _quando, ids, pacientes, vinculos in cr.fetchall():
        candidatos = set()
        for paciente, vinculo in zip(pacientes, vinculos):
            if paciente == titular:
                continue
            cr.execute("""SELECT 1 FROM gz_clinica_vinculo_evento
                           WHERE vinculo_id = %s AND tipo = 'adesao' AND id < %s LIMIT 1""",
                       (vinculo, min(ids)))
            if cr.fetchone():
                candidatos.add(paciente)
        if len(candidatos) != 1:
            duvidosos += 1
            continue
        cr.execute("""UPDATE gz_clinica_vinculo_evento SET gz_titular_anterior_id = %s
                       WHERE id = ANY(%s) AND gz_titular_anterior_id IS NULL""",
                   (candidatos.pop(), list(ids)))
        gravados += 1
    _logger.info("gz_clinica 19.0.85.7.0 (O2B): elo da linhagem gravado em %s transferência(s) "
                 "antiga(s); %s sem candidato único (ficam como estavam).", gravados, duvidosos)
