# -*- coding: utf-8 -*-
"""Popula gz.nfe.parcela para as notas que já têm XML.

O modelo nasce nesta versão. As notas anteriores já passaram pelo
compute do cronograma — mas o compute só grava parcelas quando roda, e
ele só roda quando o `xml_id` MUDA. Nota que já tinha XML não vai ser
recomputada sozinha.

Este script força o recálculo uma vez. Depois, o fluxo normal cuida:
XML novo → compute → parcelas.

Em lotes de 200 com commit: 902 notas lendo XML numa transação só
seguram lock e podem estourar o tempo do upgrade.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Nota = env["gz.nfe.recebida"].sudo()
    ids = Nota.search([("xml_id", "!=", False)]).ids
    _logger.info("gz_mcp 19.0.36.0.0: gravando parcelas de %s notas com XML.",
                 len(ids))
    total = 0
    for i in range(0, len(ids), 200):
        lote = Nota.browse(ids[i:i + 200])
        for nota in lote:
            try:
                nota._gz_gravar_parcelas(nota._gz_duplicatas())
                total += 1
            except Exception as exc:  # noqa: BLE001
                _logger.warning("Nota %s: parcelas não gravadas: %s",
                                nota.id, exc)
        cr.commit()
    _logger.info("gz_mcp 19.0.36.0.0: %s notas processadas.", total)
