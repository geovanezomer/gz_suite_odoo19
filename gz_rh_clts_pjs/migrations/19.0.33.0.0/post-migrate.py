# -*- coding: utf-8 -*-
"""Reconstrói os vínculos folha <-> holerite.

TERCEIRA E ÚLTIMA TENTATIVA (09/09/2026)
========================================
O vínculo passou por dois desenhos calculados antes deste. O primeiro
tinha regras assimétricas dos dois lados; o segundo esbarrou no fato
de `@api.depends` não alcançar a EXISTÊNCIA de outro registro — criar
um holerite não mexe em campo nenhum da folha, e o compute nunca
disparava.

Agora `folha_id` é um Many2one REAL e a folha tem o One2many inverso.
O Odoo rastreia sozinho, que era o mecanismo disponível desde o
início.

Esta migração preenche o `folha_id` dos holerites já importados, por
funcionário + competência. Sem ela o defeito sobreviveria ao upgrade
que o corrige — foi o que aconteceu duas vezes nesta mesma
funcionalidade.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Folha = env.get("gz.rh.folha")
    Holerite = env.get("gz.holerite.importado")
    if Folha is None or Holerite is None:
        return

    # SQL direto: é uma ligação por chave natural, e o ORM aqui só
    # acrescentaria voltas.
    cr.execute("""
        UPDATE gz_holerite_importado h
           SET folha_id = f.id
          FROM gz_rh_folha f
         WHERE h.employee_id = f.employee_id
           AND h.competencia = f.competencia
           AND h.folha_id IS DISTINCT FROM f.id
    """)
    ligados = cr.rowcount

    # Os campos derivados precisam ser recalculados: `situacao` é
    # conduzida pelo holerite, e sem isto a folha ficaria vinculada e
    # ainda marcada como Pendente.
    folhas = Folha.search([("gz_holerite_ids", "!=", False)])
    if folhas:
        folhas.invalidate_recordset(
            ["gz_holerite_id", "gz_holerite_situacao",
             "gz_holerite_diferenca"])
        folhas.modified(["gz_holerite_ids"])

    _logger.info(
        "GZ RH: %s holerite(s) ligado(s) à sua folha; %s folha(s) "
        "recalculada(s).", ligados, len(folhas))
