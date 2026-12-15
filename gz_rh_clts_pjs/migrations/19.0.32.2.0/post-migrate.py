# -*- coding: utf-8 -*-
"""Recalcula a Situação das folhas que já têm holerite.

O campo virou COMPUTADO E ARMAZENADO (09/09/2026). Campo assim só é
recalculado quando uma dependência muda — as folhas existentes
continuariam com o valor antigo, e o defeito relatado ("fica sempre
Pendente") sobreviveria ao upgrade que o corrige.

`post` e não `pre`: o compute precisa do registro já carregado com os
campos novos.

Só toca em folha com holerite. As demais mantêm o que a pessoa
marcou.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Folha = env.get("gz.rh.folha")
    if Folha is None:
        return
    folhas = Folha.search([("gz_holerite_id", "!=", False)])
    if not folhas:
        return
    folhas._compute_situacao_pelo_holerite()
    _logger.info(
        "GZ RH: Situação recalculada em %s folha(s) com holerite — "
        "o campo virou computado e as antigas não seriam tocadas.",
        len(folhas))
