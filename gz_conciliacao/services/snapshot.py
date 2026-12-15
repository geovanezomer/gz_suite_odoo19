# -*- coding: utf-8 -*-
"""Statement lines -> :class:`~..motor.tipos.LinhaExtrato` (decisao_admin §2.3, §3.1).

One ``search_fetch`` reads every field the engine needs; the company data
(currency, lock dates) is read once per company afterwards.  The L0 state
travels on the contract: ``conciliada``, ``adiada_ate``,
``periodo_bloqueado``, ``possivel_duplicata`` and ``moeda_estrangeira``.

No ``sudo`` here: the caller's access rules decide which lines exist.
"""
from odoo.tools import html2plaintext

from ..motor import normalizar
from ..motor.tipos import LinhaExtrato

#: Fields of ``account.bank.statement.line`` fetched in the single query.
#: ``date`` and ``narration`` live on ``account.move`` (``_inherits``) and are
#: read right after, in one query for all lines.
CAMPOS_LINHA = (
    'move_id', 'company_id', 'journal_id', 'amount', 'payment_ref',
    'transaction_details', 'partner_id', 'gzc_fitid',
    'currency_id', 'foreign_currency_id', 'is_reconciled', 'gzc_adiada_ate',
    'gzc_possivel_duplicata', 'gzc_linha_par_id',
)


def centavos(valor):
    """Monetary float (already rounded to the currency) -> signed integer cents."""
    return int(round((valor or 0.0) * 100))


def data_bloqueio(company):
    """Last locked date for bank entries of ``company`` (or ``None``).

    Same check as ``company._get_lock_date_violations(date, fiscalyear=True,
    sale=False, purchase=False, tax=False, hard=True)`` (decisao_admin §3.3
    L0), computed once per company: a date is locked when it is
    ``<= max(user_fiscalyear_lock_date, user_hard_lock_date)`` (user
    exceptions included, as in the core).
    """
    bloqueio = max(company.user_fiscalyear_lock_date, company.user_hard_lock_date)
    return bloqueio or None


def texto_bruto(registro):
    """``transaction_details`` values + plain-text ``narration`` (§3.1)."""
    nota = html2plaintext(registro.narration) if registro.narration else ''
    return normalizar.juntar_textos(registro.transaction_details, nota)


def converter(registro, bloqueios):
    """One fetched statement line -> :class:`LinhaExtrato` (``None`` if amount is 0)."""
    valor = centavos(registro.amount)
    if not valor:
        return None
    company = registro.company_id
    bloqueio = bloqueios.get(company.id)
    duplicata = bool(registro.gzc_possivel_duplicata)
    return LinhaExtrato(
        id=registro.id,
        company_id=company.id,
        journal_id=registro.journal_id.id,
        data=registro.date,
        valor=valor,
        texto=registro.payment_ref or '',
        texto_bruto=texto_bruto(registro),
        partner_id=registro.partner_id.id or None,
        fitid=registro.gzc_fitid or None,
        moeda_estrangeira=bool(
            registro.foreign_currency_id
            or (registro.currency_id and registro.currency_id != company.currency_id)),
        conciliada=bool(registro.is_reconciled),
        adiada_ate=registro.gzc_adiada_ate or None,
        periodo_bloqueado=bool(bloqueio and registro.date <= bloqueio),
        possivel_duplicata=duplicata,
        # Duplicates are detected by (date, cents): the other line has the same date.
        duplicata_de=registro.date if duplicata else None,
        linha_par_id=registro.gzc_linha_par_id.id or None,
    )


def carregar(env, dominio):
    """Fetch the statement lines of ``dominio`` and convert them.

    :returns: ``(registros, linhas)``: the recordset (ordered like
        ``linhas``) and a tuple of :class:`LinhaExtrato` ordered by
        ``(data, id)``.  Zero-amount lines are left out of both.
    """
    StLine = env['account.bank.statement.line']
    registros = StLine.search_fetch(list(dominio), list(CAMPOS_LINHA), order='id')
    # ``date``/``narration`` are stored on the move: one explicit, narrow read.
    registros.move_id.fetch(['date', 'narration'])
    bloqueios = {company.id: data_bloqueio(company) for company in registros.company_id}
    pares = [(linha, registro) for registro in registros
             for linha in (converter(registro, bloqueios),) if linha is not None]
    pares.sort(key=lambda p: (p[0].data, p[0].id))
    ordenados = StLine.browse([registro.id for _linha, registro in pares])
    return ordenados, tuple(linha for linha, _registro in pares)


def de_registros(registros):
    """Convert an existing recordset (one query, whatever its prefetch state)."""
    if not registros:
        return registros, ()
    return carregar(registros.env, [('id', 'in', registros.ids)])
