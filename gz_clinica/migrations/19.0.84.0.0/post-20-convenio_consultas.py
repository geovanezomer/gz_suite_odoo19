# -*- coding: utf-8 -*-
"""Convênio e carteirinha nas consultas antigas, onde é inequívoco (T4).

Até a versão 83 o convênio da consulta só se preenchia por onchange de
tela: o que entrou pelo portal, pelo app, pela extensão ou pelo assistente
ficou sem convênio, e o associado aparece como particular nos relatórios.
A partir da 84 o modelo calcula os dois campos (`consulta_convenio.py`),
mas o cálculo vale para o que nasce ou muda — coluna que já existe não se
recalcula sozinha. Aqui o histórico recebe a MESMA regra, uma vez:

1. consulta sem convênio e sem carteirinha cujo paciente tinha EXATAMENTE
   uma carteirinha válida na data local da consulta (ativa e na validade
   — `_gz_dominio_valido_em`) recebe o convênio e a carteirinha. Com duas
   ou mais, ou nenhuma, fica como está e entra na contagem do log:
   escolher entre dois convênios muda preço e teto, e isso não se decide
   por migração;
2. consulta COM convênio e sem carteirinha, cujo paciente tem carteirinha
   desse convênio, recebe a carteirinha (a válida na data primeiro; depois
   a ativa; depois a adesão mais recente e o maior id) — o convênio já
   estava escolhido, falta só registrar qual carteirinha;
3. a linha de procedimento ganha o convênio do preço congelado (o da
   regra aplicada; sem regra, o da consulta), e a categoria é recalculada.
   As colunas novas da linha (`categoria`, totais, data, profissional) são
   calculadas pelo próprio Odoo quando nascem, ANTES deste script — sem o
   convênio, o associado no prazo para uso do desconto sairia "particular".

A gravação passa pelo ORM com `gz_recompute_interno` (a válvula da
imutabilidade da consulta finalizada: é escrita do sistema, não edição),
para o alerta "Conferir convênio" ser recalculado junto. A data local usa
o fuso de cada filial (`res.company._gz_fuso`), como o modelo.
"""
import logging
from collections import defaultdict
from datetime import date

import pytz

from odoo import SUPERUSER_ID, api
from odoo.addons.gz_clinica.models.gz_marcas import MARCA

_logger = logging.getLogger(__name__)


def _dia_local(data_hora, fuso):
    return pytz.UTC.localize(data_hora).astimezone(fuso).date()


def _vale(vinculo, dia):
    """Mesma regra de `gz_disponivel_em` / `_gz_dominio_valido_em`."""
    return vinculo["ativo"] and (not vinculo["data_validade"]
                                 or vinculo["data_validade"] >= dia)


def _vinculos_por_paciente(cr, pacientes):
    if not pacientes:
        return {}
    cr.execute("""
        SELECT id, paciente_id, convenio_id, ativo, data_validade, data_adesao
          FROM gz_clinica_paciente_convenio
         WHERE paciente_id IN %s
    """, (tuple(pacientes),))
    por_paciente = defaultdict(list)
    for (vid, paciente, convenio, ativo, validade, adesao) in cr.fetchall():
        por_paciente[paciente].append({
            "id": vid, "convenio_id": convenio, "ativo": ativo,
            "data_validade": validade, "data_adesao": adesao})
    return por_paciente


def _gravar(env, grupos):
    """Grava {(convênio, carteirinha): [ids]} pelo ORM, um write por par."""
    Consulta = env["gz.clinica.consulta"].with_context(
        gz_recompute_interno=MARCA, tracking_disable=True)
    for (convenio, carteirinha), ids in grupos.items():
        Consulta.browse(ids).write({
            "convenio_id": convenio, "gz_carteirinha_id": carteirinha})


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    fusos = {empresa.id: empresa._gz_fuso()
             for empresa in env["res.company"].search([])}
    padrao = env["res.company"].browse()._gz_fuso()

    # ── 1. sem convênio: só onde há exatamente uma carteirinha válida ──
    cr.execute("""
        SELECT id, company_id, paciente_id, data_hora
          FROM gz_clinica_consulta
         WHERE convenio_id IS NULL AND gz_carteirinha_id IS NULL
           AND paciente_id IS NOT NULL AND data_hora IS NOT NULL
    """)
    sem_convenio = cr.fetchall()
    vinculos = _vinculos_por_paciente(cr, {r[2] for r in sem_convenio})
    grupos = defaultdict(list)
    ambiguas = sem_vinculo = 0
    for (cid, empresa, paciente, data_hora) in sem_convenio:
        dia = _dia_local(data_hora, fusos.get(empresa, padrao))
        validas = [v for v in vinculos.get(paciente, ()) if _vale(v, dia)]
        if len(validas) == 1:
            grupos[(validas[0]["convenio_id"], validas[0]["id"])].append(cid)
        elif validas:
            ambiguas += 1
        else:
            sem_vinculo += 1
    _gravar(env, grupos)
    preenchidas = sum(len(ids) for ids in grupos.values())

    # ── 2. convênio sem carteirinha: registra qual carteirinha ─────────
    cr.execute("""
        SELECT c.id, c.company_id, c.paciente_id, c.data_hora, c.convenio_id
          FROM gz_clinica_consulta c
         WHERE c.convenio_id IS NOT NULL AND c.gz_carteirinha_id IS NULL
           AND EXISTS (SELECT 1 FROM gz_clinica_paciente_convenio v
                        WHERE v.paciente_id = c.paciente_id
                          AND v.convenio_id = c.convenio_id)
    """)
    sem_carteirinha = cr.fetchall()
    vinculos = _vinculos_por_paciente(cr, {r[2] for r in sem_carteirinha})
    grupos = defaultdict(list)
    for (cid, empresa, paciente, data_hora, convenio) in sem_carteirinha:
        dia = _dia_local(data_hora, fusos.get(empresa, padrao)) \
            if data_hora else date.today()
        do_convenio = [v for v in vinculos.get(paciente, ())
                       if v["convenio_id"] == convenio]
        melhor = min(do_convenio, key=lambda v: (
            not _vale(v, dia), not v["ativo"],
            -(v["data_adesao"] or date.min).toordinal(), -v["id"]))
        grupos[(convenio, melhor["id"])].append(cid)
    _gravar(env, grupos)
    carteirinhas = sum(len(ids) for ids in grupos.values())

    # ── 3. linha: convênio do preço congelado e categoria ──────────────
    cr.execute("""
        UPDATE gz_clinica_consulta_procedimento l
           SET convenio_id = x.convenio_id
          FROM (SELECT l2.id, COALESCE(r.convenio_id, c.convenio_id) AS convenio_id
                  FROM gz_clinica_consulta_procedimento l2
                  JOIN gz_clinica_consulta c ON c.id = l2.consulta_id
                  LEFT JOIN gz_clinica_convenio_coparticipacao r
                         ON r.id = l2.regra_id
                 WHERE l2.convenio_id IS NULL) x
         WHERE x.id = l.id AND x.convenio_id IS NOT NULL
     RETURNING l.id
    """)
    linha_ids = [r[0] for r in cr.fetchall()]
    if linha_ids:
        Linha = env["gz.clinica.consulta.procedimento"]
        linhas = Linha.browse(linha_ids)
        env.invalidate_all()
        env.add_to_compute(Linha._fields["categoria"], linhas)
        linhas._recompute_recordset(["categoria"])
    env.flush_all()

    _logger.info(
        "gz_clinica post-20 (T4): %s consulta(s) receberam convênio e "
        "carteirinha (uma válida na data); ficaram como estão %s com duas "
        "ou mais carteirinhas válidas e %s sem carteirinha válida. %s "
        "consulta(s) com convênio receberam a carteirinha. %s linha(s) de "
        "procedimento receberam o convênio do preço.",
        preenchidas, ambiguas, sem_vinculo, carteirinhas, len(linha_ids))
