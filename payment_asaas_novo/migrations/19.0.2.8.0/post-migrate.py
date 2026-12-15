# -*- coding: utf-8 -*-
"""Faixas de taxa e produto de juros nos provedores que já existiam
(29/09/2026). O repasse nasce DESLIGADO: nada muda no checkout até alguém
ligar no provedor."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    provedores = env["payment.provider"].search([("code", "=", "asaas_novo")])
    # Só as faixas (modelo deste módulo). O produto dos juros NÃO é criado
    # aqui: na migração o Odoo ainda não carregou a loja, e o produto
    # nasceria sem a coluna obrigatória dela. Ele nasce no primeiro uso.
    provedores._asaas_faixas_padrao()
    _logger.info("Asaas: faixas de taxa semeadas em %s provedor(es).", len(provedores))
