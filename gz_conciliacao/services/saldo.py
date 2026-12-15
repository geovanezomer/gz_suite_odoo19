# -*- coding: utf-8 -*-
"""Bank balance × ledger balance, with the difference explained (decisao_admin §2.4 ``saldo``,
§4.1 BarraSaldo, §4.3 flow 9; T13).

Definitions (all through ``data_ate``):

* **banco** — the balance the bank informed: ``balance_end_real`` of the journal's last
  ``account.bank.statement`` dated up to ``data_ate`` (T7 writes the OFX LEDGERBAL there);
  without statements, ``saldo_final_arquivo`` (LEDGERBAL) of the last live ``gzc.importacao``
  (legacy imports). Without either, there is no informed balance: ``banco``/``diferenca`` are
  ``None`` and ``sem_saldo_informado`` is set.
* **sistema** — the ledger balance of the journal's ``default_account_id``: posted journal items
  of the journal's company (``amount_currency`` when the journal has a foreign currency).
* **diferenca** = banco − sistema.

Odoo 19 posts every statement line at creation: its liquidity line is already on the bank
account and only the counterpart waits on the suspense account. So an unreconciled line does
**not** by itself make the ledger differ from the bank: what does is a statement line the bank
did not inform (typed by hand, or after the last statement), a ledger entry on the bank account
with no statement line, a suspected duplicate, a statement line whose move is not posted or was
altered, the opening balance and gaps between statement files.

The explanation is built per item so that it **adds up exactly** to the difference (integer
cents; ``nao_explicado`` is the remainder and is zero when the statement chain is coherent):

* ``saldo_inicial`` — opening balance informed by the bank at the first statement, minus the
  ledger impact of statement lines older than that first statement (history the bank already
  folded into its opening balance);
* ``sem_extrato`` — minus the ledger items on the bank account without a statement line of this
  journal (manual entries, payments booked straight on the bank account, opening entries);
* ``duplicadas_suspeitas`` — minus the ledger impact of unreconciled lines flagged as possible
  duplicates (``gzc_possivel_duplicata``): treated as "not at the bank";
* ``nao_conciliadas`` — minus the ledger impact of statement lines the bank has **not informed**
  yet (no statement, or in a statement after the reference one): lines waiting for the bank file
  to confirm them, usually still unreconciled;
* ``fora_do_razao`` — for lines the bank informed: amount − ledger impact (move in draft or
  cancelled, liquidity line altered by hand);
* ``nao_explicado`` — banco − saldo inicial − informed lines: a gap or overlap between files.

Pure reading, no ``sudo``: the caller (``gzc.api``) checks group and company first.
"""
from datetime import timedelta

from odoo import fields

#: Pending lines older than this many days are an exception of the month report.
DIAS_PENDENCIA = 30
#: Keys of ``explicacao``, in the order the report prints them.
CHAVES_EXPLICACAO = ('nao_conciliadas', 'sem_extrato', 'duplicadas_suspeitas', 'fora_do_razao',
                     'saldo_inicial', 'nao_explicado')

_CAMPOS_LINHA = ['amount', 'date', 'statement_id', 'is_reconciled', 'gzc_possivel_duplicata',
                 'gzc_importacao_id', 'internal_index', 'gzc_estado', 'gzc_adiada_ate']


def _c(valor):
    """Float amount → integer cents (half away from zero, like ``currency.round``)."""
    return int(round((valor or 0.0) * 100))


def _r(cents):
    return cents / 100.0


def _datas(journal, data_ate, data_de):
    ate = fields.Date.to_date(data_ate) if data_ate else fields.Date.context_today(journal)
    de = fields.Date.to_date(data_de) if data_de else ate.replace(day=1)
    return de, ate


def _campo_valor(journal):
    company = journal.company_id
    if journal.currency_id and journal.currency_id != company.currency_id:
        return 'amount_currency'
    return 'balance'


def _referencia(env, journal, linhas, data_ate):
    """Informed balance: ``{fonte, saldo, base, data, informadas (ids), anteriores (ids)}`` or None.

    ``informadas``: the statement lines covered by the informed balance; ``anteriores``: the
    lines older than the first statement (or import) and outside it.
    """
    Stmt = env['account.bank.statement']
    dominio = [('journal_id', '=', journal.id), ('first_line_index', '!=', False)]
    stmts = Stmt.search_fetch(dominio, ['balance_start', 'balance_end_real', 'first_line_index',
                                        'date'], order='first_line_index, id')
    stmts = stmts.filtered(lambda s: s.date and s.date <= data_ate)
    if stmts:
        ref, primeiro = stmts[-1], stmts[0]
        validos = set(stmts.ids)
        informadas = {l.id for l in linhas if l.statement_id.id in validos}
        corte = primeiro.first_line_index
        anteriores = {l.id for l in linhas
                      if l.id not in informadas and (l.internal_index or '') < corte}
        return {'fonte': 'extrato', 'saldo': ref.balance_end_real, 'base': primeiro.balance_start,
                'data': ref.date, 'informadas': informadas, 'anteriores': anteriores,
                'statement_id': ref.id}
    Imp = env['gzc.importacao']
    imps = Imp.search_fetch(
        [('journal_id', '=', journal.id), ('estado', '=', 'importada'),
         ('data_fim', '!=', False), ('data_fim', '<=', data_ate)],
        ['saldo_inicial_arquivo', 'saldo_final_arquivo', 'data_inicio', 'data_fim'],
        order='data_fim, id')
    if imps:
        ref, primeiro = imps[-1], imps[0]
        validos = set(imps.ids)
        informadas = {l.id for l in linhas if l.gzc_importacao_id.id in validos}
        inicio = primeiro.data_inicio or primeiro.data_fim
        anteriores = {l.id for l in linhas if l.id not in informadas and l.date < inicio}
        return {'fonte': 'importacao', 'saldo': ref.saldo_final_arquivo,
                'base': primeiro.saldo_inicial_arquivo, 'data': ref.data_fim,
                'informadas': informadas, 'anteriores': anteriores, 'statement_id': False}
    return None


def _razao_por_linha(env, journal, data_ate):
    """Ledger of the bank account up to ``data_ate``: ``({statement_line_id|0: cents}, counts)``."""
    conta = journal.default_account_id
    if not conta:
        return {}, {}
    campo = _campo_valor(journal)
    grupos = env['account.move.line']._read_group(
        [('account_id', '=', conta.id), ('company_id', '=', journal.company_id.id),
         ('parent_state', '=', 'posted'), ('date', '<=', data_ate)],
        ['statement_line_id'], [f'{campo}:sum', '__count'])
    valores, contagens = {}, {}
    for linha, soma, n in grupos:
        valores[linha.id or 0] = _c(soma)
        contagens[linha.id or 0] = n
    return valores, contagens


def saldo(env, journal, data_ate, data_de=None):
    """Bank × ledger balance of ``journal`` through ``data_ate`` (see module docstring).

    :param journal: one ``account.journal`` (bank/cash/credit).
    :param data_ate: date (or ISO string); default today.
    :param data_de: start of the period used for ``progresso`` and the period exceptions;
        default the first day of ``data_ate``'s month.
    :return: ``{banco, sistema, diferenca, data_saldo, fonte_saldo, sem_saldo_informado,
        progresso: {feitas, total}, explicacao: {nao_conciliadas, sem_extrato,
        duplicadas_suspeitas, fora_do_razao, saldo_inicial, nao_explicado},
        contagens: {...}, excecoes: {...}}`` — JSON serializable.
    """
    journal.ensure_one()
    journal = journal.with_company(journal.company_id)
    env = journal.env
    de, ate = _datas(journal, data_ate, data_de)
    linhas = env['account.bank.statement.line'].search_fetch(
        [('journal_id', '=', journal.id), ('date', '<=', ate)], _CAMPOS_LINHA,
        order='internal_index, id')
    razao, n_razao = _razao_por_linha(env, journal, ate)
    ids_linhas = set(linhas.ids)

    # Ledger items without a statement line of this journal (incl. other journals' lines).
    sem_extrato_c = sum(v for k, v in razao.items() if k not in ids_linhas)
    n_sem_extrato = sum(n for k, n in n_razao.items() if k not in ids_linhas)
    sistema_c = sum(razao.values())

    ref = _referencia(env, journal, linhas, ate) if linhas or razao else None
    exp = dict.fromkeys(CHAVES_EXPLICACAO, 0)
    cont = dict.fromkeys(('nao_conciliadas', 'sem_extrato', 'duplicadas_suspeitas',
                          'fora_do_razao', 'anteriores'), 0)
    cont['sem_extrato'] = n_sem_extrato
    banco_c = None
    if ref is not None:
        banco_c = _c(ref['saldo'])
        exp['sem_extrato'] = -sem_extrato_c
        exp['saldo_inicial'] = _c(ref['base'])
        informadas_c = 0
        for linha in linhas:
            gl = razao.get(linha.id, 0)
            valor = _c(linha.amount)
            if linha.gzc_possivel_duplicata and not linha.is_reconciled:
                exp['duplicadas_suspeitas'] -= gl
                cont['duplicadas_suspeitas'] += 1
            elif linha.id in ref['informadas']:
                informadas_c += valor
                if valor != gl:
                    exp['fora_do_razao'] += valor - gl
                    cont['fora_do_razao'] += 1
            elif linha.id in ref['anteriores']:
                exp['saldo_inicial'] -= gl
                cont['anteriores'] += 1
            else:
                exp['nao_conciliadas'] -= gl
                cont['nao_conciliadas'] += 1
        # Remainder by construction: sum(exp) == banco - sistema, to the cent.
        exp['nao_explicado'] = banco_c - _c(ref['base']) - informadas_c

    periodo = linhas.filtered(lambda l: l.date >= de and l.amount)
    return {
        'banco': _r(banco_c) if banco_c is not None else None,
        'sistema': _r(sistema_c),
        'diferenca': _r(banco_c - sistema_c) if banco_c is not None else None,
        'data_saldo': fields.Date.to_string(ref['data']) if ref else None,
        'fonte_saldo': ref['fonte'] if ref else None,
        'sem_saldo_informado': ref is None,
        'moeda': (journal.currency_id or journal.company_id.currency_id).name,
        'progresso': {'feitas': len(periodo.filtered('is_reconciled')), 'total': len(periodo)},
        'explicacao': {k: _r(v) for k, v in exp.items()},
        'contagens': cont,
        'excecoes': _excecoes(env, journal, linhas, de, ate),
    }


def _soma(linhas):
    return _r(sum(_c(l.amount) for l in linhas))


def _excecoes(env, journal, linhas, de, ate):
    reg = registros_excecoes(env, journal, ate, de, linhas=linhas)
    Decisao = env['gzc.decisao']
    dom_mes = [('journal_id', '=', journal.id),
               ('create_date', '>=', fields.Datetime.to_datetime(de)),
               ('create_date', '<', fields.Datetime.to_datetime(ate + timedelta(days=1)))]
    return {
        'adiadas': {'n': len(reg['adiadas']), 'valor': _soma(reg['adiadas'])},
        'possiveis_duplicatas': {'n': len(reg['duplicatas']), 'valor': _soma(reg['duplicatas'])},
        'pendentes_30d': {'n': len(reg['pendentes_30d']), 'valor': _soma(reg['pendentes_30d'])},
        'revisar': {'n': len(reg['revisar'])},
        'sem_extrato': {'n': len(reg['sem_extrato']),
                        'valor': _r(sum(_c(a[_campo_valor(journal)]) for a in reg['sem_extrato']))},
        'automaticas': {'n': Decisao.search_count(dom_mes + [('canal', '=', 'auto'),
                                                             ('resultado', '!=', 'desfeita')])},
        'desfeitas': {'n': Decisao.search_count(dom_mes + [('resultado', '=', 'desfeita')])},
    }


def registros_excecoes(env, journal, data_ate, data_de=None, linhas=None):
    """Exception records of the month report (decisao_admin §4.3 flow 9).

    :return: dict of recordsets — ``adiadas``, ``duplicatas`` (possible duplicates not
        reconciled), ``pendentes_30d`` (pending or waiting for the pair, older than 30 days at
        ``data_ate``), ``revisar`` (decisions to review, not reviewed yet), ``sem_extrato``
        (ledger items on the bank account without a statement line of this journal).
    """
    journal = journal.with_company(journal.company_id)
    env = journal.env
    _de, ate = _datas(journal, data_ate, data_de)
    if linhas is None:
        linhas = env['account.bank.statement.line'].search_fetch(
            [('journal_id', '=', journal.id), ('date', '<=', ate)], _CAMPOS_LINHA,
            order='internal_index, id')
    limite = ate - timedelta(days=DIAS_PENDENCIA)
    abertas = linhas.filtered(lambda l: not l.is_reconciled and l.amount)
    aml = env['account.move.line']
    if journal.default_account_id:
        aml = aml.search([
            ('account_id', '=', journal.default_account_id.id),
            ('company_id', '=', journal.company_id.id), ('parent_state', '=', 'posted'),
            ('date', '<=', ate), '|', ('statement_line_id', '=', False),
            ('statement_line_id.journal_id', '!=', journal.id)], order='date, id')
    return {
        'adiadas': abertas.filtered(lambda l: l.gzc_estado == 'adiada'),
        'duplicatas': abertas.filtered('gzc_possivel_duplicata'),
        'pendentes_30d': abertas.filtered(
            lambda l: l.gzc_estado in ('pendente', 'aguardando_par') and l.date < limite),
        'revisar': env['gzc.decisao'].search([('journal_id', '=', journal.id),
                                              ('revisar', '=', True),
                                              ('revisado_em', '=', False)], order='id'),
        'sem_extrato': aml,
    }


def dominio_linhas_excecao(journal, data_ate):
    """Domain of the exportable list of exception statement lines (not reconciled or
    flagged as possible duplicate) of ``journal`` up to ``data_ate``."""
    return [('journal_id', '=', journal.id), ('date', '<=', fields.Date.to_string(data_ate)),
            ('amount', '!=', 0), '|', ('gzc_estado', '!=', 'conciliada'),
            ('gzc_possivel_duplicata', '=', True)]
