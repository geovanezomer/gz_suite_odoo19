# -*- coding: utf-8 -*-
"""Consentimento nas ferramentas de efeito definitivo (26/09/2026).

`cobranca_enviar` e `cobranca_suspender` mandavam cobranca ao cliente sem
aprovacao. O arquivo de dados delas e `noupdate="1"`: a mudanca no XML
nao chega a uma base ja instalada, so por migracao. Idempotente.
"""
import logging

_logger = logging.getLogger(__name__)

DEFINITIVAS = ("cobranca_enviar", "cobranca_suspender", "transferencia_executar")


def migrate(cr, version):
    cr.execute("""
        UPDATE ai_tool SET requires_user_consent = TRUE
         WHERE name IN %s AND requires_user_consent IS NOT TRUE
     RETURNING name
    """, (DEFINITIVAS,))
    nomes = [r[0] for r in cr.fetchall()]
    if nomes:
        _logger.info("GZ MCP: consentimento ligado em %s.", ", ".join(nomes))
