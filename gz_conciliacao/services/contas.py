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


def produto_da_conta(conta, company, saida):
    """The ONE product whose account (:func:`conta_do_produto`) is ``conta`` in ``company``.

    CONC12 (golden rule 2, "the product comes from the account"): the reverse of
    :func:`conta_do_produto`, over the same source — the product's own account, else its
    category's. Only a single, active, company-compatible product counts: with none or several
    candidates nothing is guessed (the line goes to the "Complete" queue).
    """
    Produto = conta.env['product.product']
    if not conta:
        return Produto
    tipo = 'expense' if saida else 'income'
    campo, campo_categ = 'property_account_%s_id' % tipo, 'property_account_%s_categ_id' % tipo
    Produto = Produto.with_company(company)
    empresa = ['|', ('company_id', '=', False), ('company_id', '=', company.id)]
    proprios = Produto.search(empresa + [(campo, '=', conta.id)], limit=2)
    da_categoria = Produto.search(empresa + [(campo, '=', False),
                                             ('categ_id.%s' % campo_categ, '=', conta.id)],
                                  limit=2)
    candidatos = (proprios | da_categoria).filtered(
        lambda p: conta_do_produto(p, company, saida) == conta)
    return candidatos if len(candidatos) == 1 else Produto.browse()


#: Account types that are never a "nature" line: the bank itself and the open-item accounts
#: (bills, invoices, advances) — passage legs, which carry no product (golden rule 2).
TIPOS_PASSAGEM = ('asset_cash', 'liability_credit_card', 'asset_receivable', 'liability_payable')


def contas_de_passagem(env, company, journals):
    """Accounts that are never a "nature" line on the entries of ``journals``: the technical
    accounts of ``company`` plus each journal's bank and suspense accounts."""
    return contas_tecnicas(env, company) | journals.default_account_id \
        | journals.suspense_account_id


def conta_de_natureza(conta, passagem):
    """THE nature rule for an account (golden rules 2 and 4): not a passage account
    (``passagem``, see :func:`contas_de_passagem`) nor of a passage type (bank, open items)."""
    return conta not in passagem and conta.account_type not in TIPOS_PASSAGEM


def linhas_natureza(move):
    """Counterpart lines of a bank entry that say WHAT the money was (golden rules 2 and 4).

    Everything but the passage legs: liquidity, suspense, receivable/payable (titles and
    advances), technical accounts (internal transfer, outstanding, intercompany current
    accounts) and lines reconciled with another document. These lines must carry the
    catalogue product and the partner. Same rule as :func:`dominio_natureza_incompleta` (the
    Complete queue) and the preview of ``simulacao`` (:func:`conta_de_natureza` + not matched).
    """
    company = move.company_id
    journal = move.journal_id
    passagem = contas_de_passagem(move.env, company, journal)
    return move.line_ids.filtered(
        lambda l: l.display_type not in ('line_section', 'line_note')
        and conta_de_natureza(l.account_id, passagem)
        and not l.reconciled and not l.matched_debit_ids and not l.matched_credit_ids)


def dominio_natureza_incompleta(env, company):
    """Domain on ``account.move.line``: nature lines of reconciled bank entries of ``company``
    without product or without partner (the "Complete" queue, CONC12) — the SQL form of
    :func:`linhas_natureza`."""
    journals = env['account.journal'].with_context(active_test=False).search(
        [('company_id', '=', company.id), ('type', 'in', ('bank', 'cash', 'credit'))])
    passagem = contas_de_passagem(env, company, journals)
    return [
        ('company_id', '=', company.id),
        ('parent_state', '=', 'posted'),
        ('statement_line_id', '!=', False),
        ('statement_line_id.is_reconciled', '=', True),
        ('statement_line_id.gzc_completar_dispensa', '=', False),
        ('display_type', 'not in', ('line_section', 'line_note')),
        ('account_id', 'not in', passagem.ids),
        ('account_id.account_type', 'not in', TIPOS_PASSAGEM),
        ('reconciled', '=', False),
        ('matched_debit_ids', '=', False),
        ('matched_credit_ids', '=', False),
        '|', ('product_id', '=', False), ('partner_id', '=', False),
    ]
