# -*- coding: utf-8 -*-
"""Accounts seen from the reconciliation: technical (plumbing) accounts and the product's account.

* :func:`contas_tecnicas` — accounts that only carry money between steps of Odoo's own
  machinery (the bank suspense account, outstanding receipts/payments, the internal transfer
  account, intercompany current accounts). They are never a *category*: they must not be
  offered as "usual categories" nor learned as a classification pattern.
* :func:`conta_do_produto` — the account a product posts to (expense on money out, income on
  money in), as an invoice line would take it: the product's own account or its category's.
  The company default is NOT used as a fallback: a product without an account of its own
  does not impose one.

No ``sudo``: everything read here is configuration the reconciliation user already sees.
"""


def contas_tecnicas(env, company):
    """``account.account`` recordset of technical accounts of ``company``."""
    Conta = env['account.account']
    contas = Conta.browse()
    company = company.with_env(env)
    diarios = env['account.journal'].with_context(active_test=False).search([
        ('company_id', '=', company.id)])
    contas |= diarios.suspense_account_id
    contas |= company.account_journal_suspense_account_id
    contas |= company.transfer_account_id
    # Outstanding receipts / payments: per payment method line, the company defaults created by
    # the chart template, and whatever account the payments of the company really used.
    contas |= (diarios.inbound_payment_method_line_ids
               | diarios.outbound_payment_method_line_ids).payment_account_id
    for campo in ('account_journal_payment_debit_account_id',
                  'account_journal_payment_credit_account_id'):
        conta = env.ref('account.%s_%s' % (company.id, campo), raise_if_not_found=False)
        if conta and conta._name == 'account.account':
            contas |= conta
    grupos = env['account.payment']._read_group(
        [('company_id', '=', company.id), ('outstanding_account_id', '!=', False)],
        ['outstanding_account_id'])
    for (conta,) in grupos:
        contas |= conta
    # Intercompany current accounts (the "Transfer" tab posts to them, never "Post to").
    contas |= env['gzc.par.empresa'].with_context(active_test=False).search([
        ('company_id', '=', company.id)]).account_id
    return contas


def conta_do_produto(produto, company, saida):
    """Account of ``produto`` in ``company``: expense when ``saida`` (money out), else income.

    Same source as an invoice line (product, then product category), without the company
    default fallback. Returns an empty recordset when the product has no account of its own.
    """
    if not produto:
        return produto.env['account.account']
    tmpl = produto.with_company(company).product_tmpl_id
    tipo = 'expense' if saida else 'income'
    return (tmpl['property_account_%s_id' % tipo]
            or tmpl._get_category_account('property_account_%s_categ_id' % tipo)
            or produto.env['account.account'])
