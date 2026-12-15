# -*- coding: utf-8 -*-
"""Tipo de agendamento nas consultas antigas: encaixe, retorno e urgência.

Upgrade clínico, tarefa T3 (12/10/2026). Até a versão 83, a natureza da
marcação estava espalhada em três lugares: o tipo de visita (consulta,
retorno, urgência), a caixinha de encaixe e o serviço, cujas sementes
misturavam natureza e serviço ("Consulta — Retorno", "Urgência
Odontológica"). O tipo de agendamento passa a ser a verdade única (D1/D1c),
e as consultas antigas são classificadas assim, nesta ordem:

1. **encaixe** — quem tinha a caixinha marcada vira tipo "encaixe", seja
   qual for o tipo anterior: o encaixe tem precedência, porque é o que
   libera a grade e o que o relatório de encaixes conta;
2. **retorno** — onde ainda é "consulta" e há elo de retorno
   (`gz_retorno_de_id`) ou o serviço é uma semente de retorno;
3. **urgência** — onde ainda é "consulta" e o serviço é uma semente de
   urgência;
4. por fim, `is_encaixe` é regravado igual a (tipo = "encaixe"), para as
   duas colunas não divergirem (o campo agora é calculado do tipo).

As sementes são achadas pelo xmlid (`data/tipo_consulta_data.xml`), e não
pelo nome: o dono pode ter renomeado o serviço. As sementes não são
arquivadas (D1b): são configuração do dono.

Em SQL, de propósito: não há regra de negócio a disparar (a consulta
finalizada é imutável no ORM), e é uma passada por coluna em toda a base.
"""
import logging

_logger = logging.getLogger(__name__)

#: xmlids (módulo gz_clinica) das sementes de serviço que dizem a natureza.
SERVICOS_RETORNO = ("tipo_consulta_retorno", "tipo_consulta_retorno_odonto")
SERVICOS_URGENCIA = ("tipo_consulta_urgencia", "tipo_consulta_urgencia_odonto")


def _servicos(cr, nomes):
    cr.execute("""
        SELECT res_id FROM ir_model_data
         WHERE module = 'gz_clinica'
           AND model = 'gz.clinica.tipo.consulta'
           AND name IN %s
    """, (tuple(nomes),))
    return [linha[0] for linha in cr.fetchall()]


def migrate(cr, version):
    if not version:
        return
    contagem = {}

    cr.execute("""
        UPDATE gz_clinica_consulta
           SET tipo_visita = 'encaixe'
         WHERE is_encaixe
           AND tipo_visita IS DISTINCT FROM 'encaixe'
    """)
    contagem["encaixe"] = cr.rowcount

    cr.execute("""
        UPDATE gz_clinica_consulta
           SET tipo_visita = 'retorno'
         WHERE tipo_visita = 'consulta'
           AND (gz_retorno_de_id IS NOT NULL
                OR tipo_consulta_id = ANY(%s))
    """, (_servicos(cr, SERVICOS_RETORNO),))
    contagem["retorno"] = cr.rowcount

    cr.execute("""
        UPDATE gz_clinica_consulta
           SET tipo_visita = 'urgencia'
         WHERE tipo_visita = 'consulta'
           AND tipo_consulta_id = ANY(%s)
    """, (_servicos(cr, SERVICOS_URGENCIA),))
    contagem["urgencia"] = cr.rowcount

    cr.execute("""
        UPDATE gz_clinica_consulta
           SET is_encaixe = (tipo_visita = 'encaixe')
         WHERE is_encaixe IS DISTINCT FROM (tipo_visita = 'encaixe')
    """)
    contagem["is_encaixe_regravado"] = cr.rowcount

    _logger.info(
        "gz_clinica post-10 (tipo de agendamento): %s encaixe(s), "
        "%s retorno(s), %s urgência(s) reclassificados; is_encaixe "
        "regravado em %s consulta(s).",
        contagem["encaixe"], contagem["retorno"], contagem["urgencia"],
        contagem["is_encaixe_regravado"])
