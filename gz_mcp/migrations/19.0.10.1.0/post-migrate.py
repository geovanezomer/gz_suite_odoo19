# -*- coding: utf-8 -*-
"""Classifica a situação das notas já sincronizadas.

``situacao_tipo``, ``aproveitavel`` e ``cancelada_apos_lancamento`` são
computes armazenados. Campo novo nasce vazio e o Odoo recomputa na
instalação — mas o cálculo depende de ``situacao``, que já está gravado, e
recomputo em massa de campo novo pode não disparar em todas as versões.

Forçamos explicitamente, e registramos no log quantas notas caem em cada
situação. Numa base com 94 notas sincronizadas, saber que existem duas
canceladas — e se alguma já foi lançada — é a informação que motiva a
verificação manual.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    from odoo import api, SUPERUSER_ID
    env = api.Environment(cr, SUPERUSER_ID, {})
    Recebida = env["gz.nfe.recebida"].sudo()

    notas = Recebida.search([])
    if not notas:
        return

    notas.modified(["situacao", "move_id"])
    notas.flush_recordset(
        ["situacao_tipo", "aproveitavel", "cancelada_apos_lancamento"])

    por_situacao = {}
    for nota in notas:
        por_situacao[nota.situacao_tipo] = por_situacao.get(
            nota.situacao_tipo, 0) + 1
    problematicas = notas.filtered("cancelada_apos_lancamento")

    _logger.info(
        "GZ NF-e: %s nota(s) classificada(s) por situação — %s.",
        len(notas),
        ", ".join("%s: %s" % (k, v) for k, v in sorted(por_situacao.items())))

    if problematicas:
        _logger.warning(
            "GZ NF-e: %s nota(s) CANCELADA(S) na Receita já estão lançadas "
            "como fatura. Verifique — pagar contra nota cancelada é "
            "desembolso sem documento. Notas: %s",
            len(problematicas),
            ", ".join(
                "%s (%s)" % (n.numero or n.chave, n.move_id.name or "?")
                for n in problematicas[:20]))
