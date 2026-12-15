# -*- coding: utf-8 -*-
"""CONC12 — the common case fills itself (proposal of 15/12, delivery 1).

One owner for "what a nature line gets when the person did not say":

* the **product** comes from the account (:func:`contas.produto_da_conta`, the reverse of the
  product → account rule the "Post" tab already uses), only when exactly one product posts to
  that account;
* **bank fees, IOF, interest and investment income** take the BANK as partner (Playbook 11:
  "procedência e destino"; investment income by the owner's decision of 15/12 11:15): the
  partner configured on the bank journal (``account.journal.gzc_parceiro_banco_id``). The core has no link from a bank journal to a partner
  (``res.bank`` is not a ``res.partner``), hence the field.

A bank-charge line is one whose account is a bank-charge account of the company: the
difference accounts "bank fees", "interest paid" and "interest received" of the policy, and
the accounts of the ready-made Brazilian rules "tarifa", "iof", "juros" and "rendimento"
(``services/regras.py``, ``gzc_chave = 'regra_br:<code>'``).

What still lacks a product or a partner after this goes to the "Complete" queue.
"""
from . import contas as svc_contas

#: Ready-made Brazilian rules whose lines take the bank as partner (``regras.REGRAS_BR`` codes).
REGRAS_ENCARGO = ('tarifa', 'iof', 'juros', 'rendimento')
#: Difference accounts of the policy that are bank charges (``contexto.CONTAS_DIFERENCA``).
CAMPOS_ENCARGO = ('gzc_conta_tarifa_id', 'gzc_conta_juros_pagos_id',
                  'gzc_conta_juros_recebidos_id')


def contas_encargo(company):
    """Accounts whose lines take the bank as partner in ``company`` (see module docstring)."""
    env = company.env
    contas = env['account.account']
    for campo in CAMPOS_ENCARGO:
        contas |= company[campo]
    from .regras import PREFIXO_BR
    regras = env['account.reconcile.model'].with_context(active_test=False).search([
        ('company_id', '=', company.id),
        ('gzc_chave', 'in', [PREFIXO_BR + codigo for codigo in REGRAS_ENCARGO])])
    return contas | regras.line_ids.account_id


def parceiro_banco(journal):
    """The partner of the bank of ``journal`` (empty when not configured)."""
    return journal.gzc_parceiro_banco_id


def produto(conta, company, saida):
    """Product a nature line on ``conta`` gets when none was chosen."""
    return svc_contas.produto_da_conta(conta, company, saida)


def parceiro(conta, journal, encargos=None):
    """Partner a nature line on ``conta`` gets when none was chosen (bank charges and investment
    income only)."""
    if encargos is None:
        encargos = contas_encargo(journal.company_id)
    if conta in encargos:
        return parceiro_banco(journal)
    return journal.env['res.partner']
