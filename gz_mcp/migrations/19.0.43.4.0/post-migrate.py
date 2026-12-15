# -*- coding: utf-8 -*-
"""Sugere uma conta padrão de nota de entrada em cada empresa.

08/09/2026: "Lançar Fatura" a partir do XML falhava com "Conta
necessária ausente na linha contábil" quando nem a memória nem o mapa
de código de serviço sabiam responder — o que é o caso de toda
empresa que ainda não tem histórico.

Semear uma sugestão evita que o operador descubra o problema no
primeiro lançamento e tenha de sair procurando onde configurar. A
escolha continua dele: quem já tiver definido uma conta não é
tocado, e a sugestão pode ser trocada na tela a qualquer momento.

Procura, nesta ordem: uma conta de custo de serviço pelo nome, depois
qualquer `expense_direct_cost`, depois qualquer `expense`. Não achando
nada, deixa vazio — inventar conta em plano contábil alheio é pior
que deixar o operador escolher.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Conta = env["account.account"]
    semeadas = 0
    for company in env["res.company"].search([]):
        if company.gz_conta_padrao_nfse_id:
            continue
        conta = Conta.with_company(company).search([
            ("company_ids", "in", company.id),
            ("active", "=", True),
            ("account_type", "=", "expense_direct_cost"),
            "|", ("name", "ilike", "servi"), ("name", "ilike", "custo"),
        ], limit=1)
        if not conta:
            conta = Conta.with_company(company).search([
                ("company_ids", "in", company.id),
                ("active", "=", True),
                ("account_type", "=", "expense_direct_cost"),
            ], limit=1)
        if not conta:
            conta = Conta.with_company(company).search([
                ("company_ids", "in", company.id),
                ("active", "=", True),
                ("account_type", "=", "expense"),
            ], limit=1)
        if conta:
            company.gz_conta_padrao_nfse_id = conta.id
            semeadas += 1
            _logger.info(
                "GZ MCP: conta padrão de nota de entrada em %s -> %s",
                company.name, conta.display_name)
    if semeadas:
        _logger.info(
            "GZ MCP: %s empresa(s) com conta padrão sugerida. Confira "
            "em Configurações > MCP Gateway antes do primeiro "
            "lançamento.", semeadas)
