# -*- coding: utf-8 -*-
"""Application kernel: books a reconciliation decision on the statement line's own move.

decisao_admin D6 / §3.5 "Ao aplicar" / §3.6 / §3.7; parecer_odoo §1.0.

Invariants (each one has a test in ``tests/test_aplicador.py``):

* the statement line's move keeps **exactly one** liquidity line, whose
  balance never changes (the bank is moved once, by the statement line —
  the D-9 defect booked it twice);
* every counterpart goes in **one** ``write`` on the move with
  ``skip_readonly_check`` and ``Command.update``/``Command.create``, built
  from ``_prepare_move_line_default_vals``; the move stays posted: no
  ``button_draft``/``action_post`` (D-8);
* the difference is **calculated**, ``-(liquidity + Σ counterparts)``, never
  chosen (D-2); its account comes from the company policy;
* ``partner_id``/``payment_ref``/``amount`` are never written on the
  statement line (``_synchronize_to_moves`` would delete the counterparts):
  the partner goes on the liquidity line inside the same ``write``;
* ``reconcile()`` only pairs items of one company (one per target);
  intercompany is one side in each company's statement move against the
  pair's intercompany account, never a cross-company reconcile, never
  ``sudo`` to write in the other company;
* ``move.checked`` is never written (decisao_admin V1);
* the whole application runs inside a savepoint: any failure leaves the
  database as it was.

Phase 1: company currency only (lines or items in another currency are refused).

The §3.6 rules (materiality, account per direction/sign) come from
``motor/diferenca.py`` — the same functions the engine uses to suggest — so
suggest and apply cannot disagree. The kernel still recomputes Δ from the
residuals re-read under lock: it never trusts the client's numbers.
"""
import logging

from markupsafe import Markup

from odoo import Command, fields
from odoo.exceptions import AccessError, ConcurrencyError, LockError, UserError
from odoo.tools import SQL, plaintext2html
from odoo.tools.misc import formatLang

from ..motor import VERSAO_MOTOR
from ..motor import diferenca as motor_diferenca
from . import aprendizado, auditoria, contexto, preencher, sugestoes
from . import contas as svc_contas
from .snapshot import centavos

_logger = logging.getLogger(__name__)

GRUPO_OPERADOR = 'gz_conciliacao.group_gzc_operador'
GRUPO_GESTOR = 'gz_conciliacao.group_gzc_gestor'

ACOES = ('casar', 'lancar', 'transferir', 'intercompany')
MODOS_DIFERENCA = ('baixar', 'parcial', 'adiantamento')
RESULTADOS_EFETIVOS = ('aceitou', 'ajustou', 'manual')
#: CONC12: a correction is a version too (the line keeps being reconciled).
RESULTADOS_VERSAO = RESULTADOS_EFETIVOS + ('corrigida',)
CANAIS = ('ui', 'lote', 'auto', 'mcp', 'importacao')
CANAIS_SEM_CLIQUE = ('lote', 'auto')
TIPOS_LIQUIDEZ = ('asset_cash', 'liability_credit_card')

#: Keys accepted in the ``decisao`` dict (decisao_admin §2.4).
CHAVES_DECISAO = frozenset({
    'acao', 'aml_ids', 'valores', 'linhas_irmas', 'rateio', 'diferenca',
    'journal_destino_id', 'company_destino_id', 'linha_par_id', 'partner_id',
    'justificativa', 'sugestao_impressao', 'nota',
})
#: Longest "note for the record" kept on the chatter (2611: the field under the panel).
NOTA_MAX = 2000
CHAVES_RATEIO = frozenset({'account_id', 'valor', 'partner_id', 'product_id',
                           'analytic_distribution', 'rotulo'})


class SugestaoMudou(UserError):
    """The suggestion the user confirmed is no longer the current one (§3.5).

    Nothing was written. The API catches it, recalculates the line and asks
    the user to review.
    """


# =============================================================================
# Public API
# =============================================================================

def aplicar(env, st_line, decisao, chave, canal='ui', sugestao=None, lote=None):
    """Book ``decisao`` on ``st_line`` (decisao_admin §3.7). Idempotent per (line, key).

    :param env: environment of the user acting (never sudo for the booking).
    :param st_line: one ``account.bank.statement.line``.
    :param dict decisao: decision in the §2.4 schema (``acao`` = ``casar`` |
        ``lancar`` | ``transferir`` | ``intercompany``; ``transferir`` with a
        ``company_destino_id`` of another company is treated as intercompany).
    :param str chave: client UUID of the click; same key → same result.
    :param str canal: ``ui`` | ``lote`` | ``auto`` | ``mcp`` | ``importacao``.
    :param sugestao: the ``gzc.sugestao`` the user saw (default: the line's
        current suggestion); decides ``resultado`` and the fingerprint check.
    :param lote: optional ``gzc.lote`` the decision belongs to.
    :return: ``{ok, repetida, decisao_id, decisao_ids, move_id, move_ids,
        linha_ids, revisar, mensagem}``.
    :raises SugestaoMudou: the fingerprint sent differs from the current one.
    :raises LockError: another transaction holds the line or a target item.
    :raises UserError/AccessError: actionable message, nothing written.
    """
    _exigir_grupo(env, GRUPO_OPERADOR)
    if not chave:
        raise UserError(env._(
            "This reconciliation request has no key. Reload the screen and confirm again."))
    if canal not in CANAIS:
        raise UserError(env._("Unknown reconciliation channel %(canal)s. Reload the screen and "
                              "try again.", canal=canal))
    st_line = _linha_da_empresa(env, st_line)
    env = st_line.env

    _reservar_clique(env, st_line, chave)
    feita = _decisao_da_chave(env, st_line, chave)
    if feita:
        return _resultado(env, feita, repetida=True)

    d = _normalizar_decisao(env, decisao)
    company = st_line.company_id
    if d['acao'] == 'transferir' and d['company_destino_id'] \
            and d['company_destino_id'] != company.id:
        d['acao'] = 'intercompany'

    _exigir_aberta(env, st_line)
    _exigir_periodo_aberto(env, st_line)
    _exigir_moeda_empresa(env, st_line)

    if sugestao is None:
        sugestao = st_line.gzc_sugestao_id
    if sugestao and sugestao.statement_line_id != st_line:
        sugestao = env['gzc.sugestao']

    with env.cr.savepoint():
        resultado = _Aplicacao(env, st_line, d, chave, canal, sugestao, lote).executar()
    ids = resultado['linha_ids']
    env.cr.postcommit.add(lambda: _logger.info(
        "gzc aplicar: lines %s, decisions %s, channel %s, engine %s",
        ids, resultado['decisao_ids'], canal, VERSAO_MOTOR))
    return resultado


def desfazer(env, st_lines, motivo, chave, canal='ui', lote=None, texto=None, total=False):
    """Undo the reconciliation of ``st_lines`` (decisao_admin §3.7 "Desfazer").

    Native ``action_undo_reconciliation`` per line, plus: intercompany pair
    undone on both sides and ``gzc_linha_par_id`` cleared on both; a
    ``desfeita`` decision linked to the original; ``aprendizado.registrar(...,
    'desfez')``. Each line runs in its own savepoint: a refused line does not
    stop the others.

    Operators undo one line they reconciled themselves today — the day of the
    branch (CONC12, ``versoes.exigir_autoria``) — not automatic ones; everything
    else (several lines, automatic, other users, lines reconciled outside this
    module) needs a Manager, who must also write a free text when it is not
    their own work of the day.

    CONC12: ``motivo`` is one of the four one-tap reasons (``versoes.MOTIVOS``)
    or a free text; ``texto`` adds a free text. When the current version of the
    line is a correction, Undo goes back to the previous version (the line stays
    reconciled); otherwise the line goes back to "To reconcile".

    ``total=True`` (owner's decision of 15/12, MCP ``desconciliar_linhas``): the line always
    goes back to "To reconcile" — every version and the matching undone together, never a bill
    reopened while the bank line stays in Done.

    :return: ``{feitas: [ids], repetidas: [ids], recusadas: [{id, motivo}],
        decisao_ids: [ids]}``.
    """
    _exigir_grupo(env, GRUPO_OPERADOR)
    if not chave:
        raise UserError(env._("This undo request has no key. Reload the screen and try again."))
    from . import versoes
    motivo, livre = versoes.texto_motivo(env, motivo, texto)
    if not motivo:
        raise UserError(env._(
            "Tell why you are undoing this reconciliation: the reason is kept in the audit "
            "trail."))
    st_lines = st_lines.exists()
    gestor = _e_gestor(env)
    if len(st_lines) > 1 and not gestor:
        raise AccessError(env._(
            "Undoing several lines at once needs the Reconciliation Manager role. Undo one "
            "line at a time, or ask a Manager."))

    feitas, repetidas, recusadas, decisoes = [], [], [], []
    lotes = {}
    for linha in st_lines:
        try:
            linha = _linha_da_empresa(env, linha)
            lenv = linha.env
            ja = _decisao_da_chave(lenv, linha, chave)
            if ja and ja.resultado == 'desfeita':
                repetidas.append(linha.id)
                continue
            lote_linha = lote
            if lote_linha is None and len(st_lines) > 1:
                company = linha.company_id
                if company.id not in lotes:
                    lotes[company.id] = auditoria.obter_lote(lenv, company, chave, 'desfazer')[0]
                lote_linha = lotes[company.id]
            with lenv.cr.savepoint():
                novas = _desfazer_linha(lenv, linha, motivo, chave, canal, lote_linha, gestor,
                                        livre, total=total)
            feitas.extend(d.statement_line_id.id for d in novas)
            decisoes.extend(novas.ids)
        except UserError as erro:  # AccessError and LockError are UserErrors
            recusadas.append({'id': linha.id, 'motivo': str(erro.args[0] if erro.args else erro)})
    if feitas:
        env.cr.postcommit.add(lambda: _logger.info(
            "gzc desfazer: lines %s, decisions %s, channel %s", feitas, decisoes, canal))
    return {'feitas': feitas, 'repetidas': repetidas, 'recusadas': recusadas,
            'decisao_ids': decisoes}


def aviso_produto_conta(env, company, produto, conta, saida):
    """Product and account must tell the same story (management report by product, accounting
    by account). A different account is allowed but goes to the Manager's review: the text of
    that review, or ``None``. One owner for Apply and Correct (CONC12)."""
    da_produto = svc_contas.conta_do_produto(produto, company, saida)
    if produto and da_produto and da_produto != conta:
        return env._(
            "Account %(conta)s differs from the account of product %(produto)s "
            "(%(esperada)s).", conta=conta.with_company(company).display_name,
            produto=produto.display_name,
            esperada=da_produto.with_company(company).display_name)
    return None


# =============================================================================
# Pre-checks
# =============================================================================

def _e_gestor(env):
    return env.su or env.user.has_group(GRUPO_GESTOR)


def _exigir_grupo(env, grupo):
    if env.su or env.user.has_group(grupo):
        return
    if grupo == GRUPO_GESTOR:
        raise AccessError(env._(
            "This action needs the Reconciliation Manager role. Ask a Manager to do it or to "
            "grant you the role."))
    raise AccessError(env._(
        "Reconciling bank lines needs the Reconciliation Operator role. Ask a Manager to "
        "grant it to you."))


def _tem_empresa(env, company):
    """The user may act in ``company`` (selected or not in the switcher)."""
    return env.su or company.id in env.user._get_company_ids()


def _linha_da_empresa(env, st_line):
    """The line, bound to its own company, after checking the user may work on it."""
    st_line.ensure_one()
    if not st_line.exists():
        raise UserError(env._(
            "This bank line no longer exists (it was deleted or its import was undone). "
            "Reload the queue."))
    # sudo only to read the company of a line the user may not see.
    company = st_line.sudo().company_id
    if not env.su and company not in env.companies:
        raise AccessError(env._(
            "The bank line belongs to %(company)s, which is not selected in the company "
            "switcher. Select it and try again.", company=company.display_name))
    return st_line.with_company(company)


def _reservar_clique(env, st_line, chave):
    """Same line + same key already being saved by another transaction (double click, retry
    of the client, MCP replay): wait for it to finish, then ask for a retry (V27, audit B-2).

    A transaction-scoped advisory lock on ``(line, key)``: the first request holds it until it
    commits or rolls back. The second one waits for that moment and raises
    ``ConcurrencyError``, which the RPC layer (``odoo.service.model.retrying``) answers by
    running the call again in a new transaction — where the first decision is visible, so the
    answer is ``repetida=True`` (or the normal flow, if the first one failed). Different keys
    never wait here: they meet the row locks of the kernel (readable ``LockError``).
    """
    chaves = SQL("%s, hashtext(%s)", st_line.id, 'gzc:' + chave)
    livre = env.execute_query(SQL("SELECT pg_try_advisory_xact_lock(%s)", chaves))[0][0]
    if livre:
        return
    env.execute_query(SQL("SELECT pg_advisory_xact_lock(%s)", chaves))
    raise ConcurrencyError(env._(
        "This reconciliation is already being saved (the same click arrived twice). Reload the "
        "line in a moment: it shows as reconciled once the first request finishes."))


def _decisao_da_chave(env, st_line, chave):
    return env['gzc.decisao'].search(
        [('statement_line_id', '=', st_line.id), ('chave', '=', chave)], limit=1)


def _ultima_decisao_efetiva(env, st_line):
    """The current version of the line: last apply or correction not undone afterwards.

    CONC12: an undone CORRECTION only removes that version (the previous one is current
    again); an undone apply ends the history (the line went back to "To reconcile").
    """
    Decisao = env['gzc.decisao']
    desfeitas = set()
    for decisao in Decisao.search([('statement_line_id', '=', st_line.id)], order='id desc'):
        if decisao.resultado == 'desfeita':
            if decisao.decisao_desfeita_id.resultado != 'corrigida':
                return Decisao
            desfeitas.add(decisao.decisao_desfeita_id.id)
            continue
        if decisao.id in desfeitas:
            continue
        if decisao.resultado in RESULTADOS_VERSAO:
            return decisao
    return Decisao


def _exigir_aberta(env, st_line):
    _liquidez, _transitoria, outras = st_line._seek_for_lines()
    if not st_line.is_reconciled and not outras:
        return
    if st_line.is_reconciled:
        anterior = _ultima_decisao_efetiva(env, st_line)
        if anterior:
            raise UserError(env._(
                "This line was already reconciled by %(user)s on %(when)s. Reload the queue; "
                "to change it, undo it first.",
                user=anterior.user_id.name,
                when=fields.Datetime.to_string(
                    fields.Datetime.context_timestamp(anterior, anterior.create_date))[:16]))
        raise UserError(env._(
            "This line was already reconciled outside the Reconcile screen. Reload the queue; "
            "to change it, undo it first."))
    raise UserError(env._(
        "This line has manual journal items and is only partly reconciled. Undo its "
        "reconciliation first, then reconcile it here."))


def _violacoes_periodo(company, data):
    return company._get_lock_date_violations(
        data, fiscalyear=True, sale=False, purchase=False, tax=False, hard=True)


def _exigir_periodo_aberto(env, st_line):
    violacoes = _violacoes_periodo(st_line.company_id, st_line.date)
    if violacoes:
        raise UserError(env._(
            "The bank line of %(date)s is in a locked period (%(locks)s), so it cannot be "
            "changed. Ask a Manager to move the lock date, or leave it as it is.",
            date=fields.Date.to_string(st_line.date),
            locks=env['res.company']._format_lock_dates(violacoes)))


def _exigir_moeda_empresa(env, st_line):
    company_currency = st_line.company_id.currency_id
    journal_currency = st_line.journal_id.currency_id
    if st_line.foreign_currency_id or (journal_currency and journal_currency != company_currency):
        raise UserError(env._(
            "Lines in a foreign currency are not reconciled by this screen yet. Reconcile "
            "this one from the journal's statement lines in Accounting."))


def _exigir_forma_padrao(env, st_line):
    """Exactly one liquidity line and one suspense line (fresh statement line)."""
    liquidez, transitoria, outras = st_line._seek_for_lines()
    if len(liquidez) != 1 or len(transitoria) != 1 or outras:
        raise UserError(env._(
            "The journal entry of this bank line has an unexpected shape (%(n)s items on the "
            "bank account). Undo its reconciliation in Accounting and try again.",
            n=len(liquidez)))
    return liquidez, transitoria


def _travar(env, registros, **kwargs):
    try:
        registros.lock_for_update(**kwargs)
    except LockError:
        raise LockError(env._(
            "Someone else is reconciling this line or one of the selected items right now. "
            "Wait a moment, reload the line and try again.")) from None


# =============================================================================
# Decision normalisation
# =============================================================================

def _int_ou_none(env, valor, nome):
    if valor in (None, False, ''):
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        raise UserError(env._("Invalid value for %(campo)s in the reconciliation request. Reload the "
                              "screen and try again.",
                              campo=nome)) from None


def _ints(env, valores, nome):
    if not valores:
        return []
    if not isinstance(valores, (list, tuple)):
        raise UserError(env._("Invalid value for %(campo)s in the reconciliation request. Reload the "
                              "screen and try again.",
                              campo=nome))
    return [_int_ou_none(env, v, nome) for v in valores]


def _float(env, valor, nome):
    try:
        return float(valor)
    except (TypeError, ValueError):
        raise UserError(env._("Invalid amount for %(campo)s in the reconciliation request. Reload the "
                              "screen and try again.",
                              campo=nome)) from None


def exigir_chave(env, chave):
    """The idempotency key of a request from the screen/API, as text (refused when empty)."""
    chave = (chave or '').strip() if isinstance(chave, str) else chave
    if not chave:
        raise UserError(env._("This request has no key. Reload the screen and try again."))
    return str(chave)


# =============================================================================
# What a counterpart line may carry — ONE owner for Apply, Correct and Complete
# =============================================================================

def validar_conta(env, conta, linha, papel):
    """A counterpart account of ``linha``: active, of its company, never a liquidity or suspense
    account (D-9) nor off-balance. ``papel`` names the account in the refusal."""
    Account = env['account.account']
    if not conta.exists() or not conta.active:
        raise UserError(env._(
            "The %(papel)s account no longer exists or is archived. Choose another account.",
            papel=papel))
    if not conta.filtered_domain(Account._check_company_domain(linha.company_id)):
        raise UserError(env._(
            "The account %(conta)s does not belong to %(company)s. Choose an account of "
            "this company.", conta=conta.display_name, company=linha.company_id.display_name))
    journal = linha.journal_id
    if conta in (journal.default_account_id | journal.suspense_account_id) \
            or conta.account_type in TIPOS_LIQUIDEZ:
        raise UserError(env._(
            "%(conta)s is a bank, cash or suspense account and cannot be the counterpart of "
            "a bank line: that would move the bank twice. To move money between bank "
            "accounts, use Transfer.", conta=conta.display_name))
    if conta.account_type == 'off_balance':
        raise UserError(env._(
            "%(conta)s is an off-balance account and cannot be used here. Choose another "
            "account.", conta=conta.display_name))
    return conta


def validar_parceiro(env, company, partner_id):
    """Partner chosen for a line of ``company`` (empty when none): it exists and is shared or of
    ``company`` — ``account.move.line.partner_id`` has no ``check_company`` (CONC12 SEG-8)."""
    if not partner_id:
        return env['res.partner']
    parceiro = env['res.partner'].browse(partner_id).exists()
    if not parceiro:
        raise UserError(env._("The selected partner no longer exists. Choose another one."))
    if parceiro.sudo().company_id and parceiro.sudo().company_id != company:
        raise UserError(env._(
            "%(parceiro)s belongs to another company and cannot be used in %(company)s. Choose "
            "another partner.", parceiro=parceiro.sudo().display_name,
            company=company.display_name))
    return parceiro


def validar_produto(env, company, product_id):
    """Product chosen for a line of ``company`` (empty when none): exists, shared or of it."""
    produto = env['product.product']
    if not product_id:
        return produto
    produto = produto.browse(product_id).exists()
    if not produto or (produto.company_id and produto.company_id != company):
        raise UserError(env._("The product is not available in %(company)s. Choose another "
                              "product.", company=company.display_name))
    return produto


def validar_analitica(env, company, distribuicao):
    """Analytic accounts of a distribution ``{"id[,id]": %}``: they exist and are shared or of
    ``company`` (CONC12 SEG-8)."""
    ids = set()
    for chave in (distribuicao or {}):
        for parte in str(chave).split(','):
            if parte.strip():
                ids.add(_int_ou_none(env, parte.strip(), 'analytic_distribution'))
    if not ids:
        return
    contas = env['account.analytic.account'].sudo().browse(sorted(ids)).exists()
    alheias = contas.filtered(lambda c: c.company_id and c.company_id != company)
    if len(contas) != len(ids) or alheias:
        raise UserError(env._(
            "The analytic account no longer exists or belongs to another company than "
            "%(company)s. Choose the analytic account again.", company=company.display_name))


def _normalizar_decisao(env, decisao):
    if not isinstance(decisao, dict):
        raise UserError(env._("The reconciliation request is malformed. Reload the screen."))
    desconhecidas = sorted(set(decisao) - CHAVES_DECISAO)
    if desconhecidas:
        raise UserError(env._(
            "The reconciliation request has unknown fields: %(campos)s. Reload the screen; "
            "if it happens again, ask your administrator to update the module.",
            campos=", ".join(desconhecidas)))
    acao = decisao.get('acao')
    if acao not in ACOES:
        raise UserError(env._(
            "Choose what to do with the line: match open items, post to an account or "
            "transfer."))
    diferenca = decisao.get('diferenca') or {}
    if not isinstance(diferenca, dict):
        raise UserError(env._("Invalid difference in the reconciliation request. Reload the screen "
                              "and choose the difference again."))
    modo = diferenca.get('modo') or None
    if modo not in (None,) + MODOS_DIFERENCA:
        raise UserError(env._("Unknown way to treat the difference: %(modo)s. Choose write-off, "
                              "partial payment or advance.", modo=modo))
    valores = decisao.get('valores') or {}
    if not isinstance(valores, dict):
        raise UserError(env._("Invalid amounts per item in the reconciliation request. Reload the "
                              "screen and try again."))
    rateio = []
    for item in decisao.get('rateio') or []:
        if not isinstance(item, dict) or set(item) - CHAVES_RATEIO:
            raise UserError(env._("Invalid split line in the reconciliation request. Reload the screen "
                                  "and split the line again."))
        analitico = item.get('analytic_distribution') or {}
        if not isinstance(analitico, dict):
            raise UserError(env._("Invalid analytic distribution in the split. Choose the analytic "
                                  "account again."))
        rateio.append({
            'account_id': _int_ou_none(env, item.get('account_id'), 'account_id'),
            'valor': _float(env, item.get('valor'), 'valor'),
            'partner_id': _int_ou_none(env, item.get('partner_id'), 'partner_id'),
            'product_id': _int_ou_none(env, item.get('product_id'), 'product_id'),
            'analytic_distribution': {str(k): _float(env, v, 'analytic_distribution')
                                      for k, v in analitico.items()},
            'rotulo': (item.get('rotulo') or '').strip(),
        })
    return {
        'acao': acao,
        'aml_ids': _ints(env, decisao.get('aml_ids'), 'aml_ids'),
        'valores': {_int_ou_none(env, k, 'valores'): abs(_float(env, v, 'valores'))
                    for k, v in valores.items()},
        'linhas_irmas': _ints(env, decisao.get('linhas_irmas'), 'linhas_irmas'),
        'rateio': rateio,
        'modo': modo,
        'diferenca_account_id': _int_ou_none(env, diferenca.get('account_id'), 'account_id'),
        'journal_destino_id': _int_ou_none(env, decisao.get('journal_destino_id'),
                                           'journal_destino_id'),
        'company_destino_id': _int_ou_none(env, decisao.get('company_destino_id'),
                                           'company_destino_id'),
        'linha_par_id': _int_ou_none(env, decisao.get('linha_par_id'), 'linha_par_id'),
        'partner_id': _int_ou_none(env, decisao.get('partner_id'), 'partner_id'),
        'justificativa': (decisao.get('justificativa') or '').strip(),
        'sugestao_impressao': decisao.get('sugestao_impressao') or '',
        'nota': _nota(env, decisao.get('nota')),
    }


def _nota(env, valor):
    """The "note for the record / tracking" typed under the panel: plain text, trimmed,
    at most ``NOTA_MAX`` characters (anything else is refused, never silently dropped)."""
    if valor in (None, False):
        return ''
    if not isinstance(valor, str):
        raise UserError(env._("Invalid note in the reconciliation request. Reload the screen and "
                              "type the note again."))
    valor = valor.strip()
    if len(valor) > NOTA_MAX:
        raise UserError(env._("The note is too long (%(n)s characters; the limit is %(max)s). "
                              "Shorten it and confirm again.", n=len(valor), max=NOTA_MAX))
    return valor


# =============================================================================
# Difference rules (§3.6): one source, ``motor/diferenca.py`` (T5) on the
# company's ``ConfigEmpresa`` (``services/contexto.py``, T9), in integer cents.
# =============================================================================

def _config(company):
    return contexto.config_empresa(company, com_historico=False)


def _conta_diferenca_padrao(company, valor_linha, delta):
    """Policy account for a write-off of ``delta = |line| − Σ|items|`` (§3.6, V7-a)."""
    cfg = _config(company)
    linha_c, delta_c = centavos(valor_linha), centavos(delta)
    arredondamento = cfg.conta_diferenca('arredondamento')
    if cfg.tol_valor > 0 and abs(delta_c) <= cfg.tol_valor and arredondamento:
        conta_id = arredondamento
    else:
        conta_id = cfg.conta_diferenca(motor_diferenca.natureza_baixa(linha_c, delta_c, cfg))
    return company.env['account.account'].browse(conta_id or [])


def _contas_diferenca_configuradas(company):
    contas = company.env['account.account']
    for _natureza, campo in contexto.CONTAS_DIFERENCA:
        contas |= company[campo]
    return contas


def _diferenca_material(company, delta, base):
    """Material = ``|Δ| > min(gzc_dif_abs, gzc_dif_pct % · R)`` (§3.6)."""
    return not motor_diferenca.imaterial(centavos(delta), centavos(base), _config(company))


# =============================================================================
# Application
# =============================================================================

class _Aplicacao:
    """One ``aplicar`` call: plans every affected line, books, reconciles, audits."""

    def __init__(self, env, st_line, d, chave, canal, sugestao, lote):
        self.env = env
        self.st_line = st_line
        self.d = d
        self.chave = chave
        self.canal = canal
        self.sugestao = sugestao
        self.lote = lote
        self.company = st_line.company_id
        self.currency = self.company.currency_id
        self.revisar = []           # policy violations (motivo_revisar)
        self.planos = []            # [{'linha', 'specs', 'parceiro_liquidez'}]
        self.pares = []             # [(plano_idx, spec_idx, alvo aml | (plano_idx, spec_idx))]
        self.esperado = {}          # aml_id -> expected residual after reconcile
        self.diferenca = 0.0
        self.diferenca_conta = self.env['account.account']
        self.regra = self.env['account.reconcile.model']
        self.vinculo_par = None     # (line A, line B or id) for intercompany
        self.mensagem = ''

    # ------------------------------------------------------------- helpers
    def _(self, *args, **kwargs):
        return self.env._(*args, **kwargs)

    def _round(self, valor):
        return self.currency.round(valor)

    def _zero(self, valor):
        return self.currency.is_zero(valor)

    def _spec(self, conta, balance, parceiro=None, nome=None, analitico=None, produto=None,
              regra=None):
        return {'conta': conta, 'balance': self._round(balance),
                'parceiro': parceiro or self.env['res.partner'], 'nome': nome,
                'analitico': analitico or {}, 'produto': produto or self.env['product.product'],
                'regra': regra or self.env['account.reconcile.model']}

    def _validar_conta(self, conta, linha, papel):
        return validar_conta(self.env, conta, linha, papel)

    def _parceiro(self, partner_id):
        return validar_parceiro(self.env, self.company, partner_id)

    def _linha_irma(self, linha_id, papel):
        linha = self.env['account.bank.statement.line'].browse(linha_id).exists()
        if not linha:
            raise UserError(self._(
                "The %(papel)s bank line no longer exists. Reload the line.", papel=papel))
        if linha.sudo().company_id != self.company:
            raise UserError(self._(
                "The %(papel)s bank line belongs to another company. Reload the line.",
                papel=papel))
        return linha.with_company(self.company)

    def _preparar_linha_extra(self, linha):
        """Checks every additional line (sister, transfer side) must pass before booking."""
        _exigir_aberta(self.env, linha)
        _exigir_periodo_aberto(self.env, linha)
        _exigir_moeda_empresa(self.env, linha)

    # ---------------------------------------------------------------- flow
    def executar(self):
        acao = self.d['acao']
        linhas = self.st_line
        amls = self.env['account.move.line']
        if acao == 'casar':
            amls = self._amls_alvo()
            linhas |= self._irmas()
        elif acao == 'transferir':
            amls, par = self._alvos_transferencia()
            linhas |= par
        elif acao == 'intercompany':
            pass
        # Locks first (SKIP LOCKED: never waits), then re-read and re-check.
        _travar(self.env, linhas)
        if amls:
            _travar(self.env, amls, allow_referencing=True)
        linhas.invalidate_recordset()
        amls.invalidate_recordset()
        for linha in linhas:
            _exigir_aberta(self.env, linha)
        if any(aml.reconciled for aml in amls):
            raise UserError(self._(
                "One of the selected items was settled in the meantime. Reload the line and "
                "choose again."))
        self._conferir_impressao()
        self.resultado = self._resultado_vs_sugestao()

        if acao == 'casar':
            self._planejar_casar(amls, linhas - self.st_line)
        elif acao == 'lancar':
            self._planejar_lancar()
        elif acao == 'transferir':
            self._planejar_transferencia(amls, linhas - self.st_line)
        else:
            self._planejar_intercompany()
        self._politica()

        gravadas = [self._gravar(plano) for plano in self.planos]
        self._conciliar(gravadas)
        self._vincular_par()
        self._pos_condicao(gravadas)
        decisoes = self._auditar(gravadas)
        return {
            'ok': True,
            'repetida': False,
            'decisao_id': decisoes[0].id,
            'decisao_ids': decisoes.ids,
            'move_id': self.st_line.move_id.id,
            'move_ids': [p['linha'].move_id.id for p in self.planos],
            'linha_ids': [p['linha'].id for p in self.planos],
            'revisar': bool(self.revisar),
            'mensagem': self.mensagem or self._("Reconciled."),
        }

    # ------------------------------------------------------- fingerprint
    def _conferir_impressao(self):
        """§3.5: the user confirmed a suggestion; if it changed since, write nothing.

        The fingerprint sent must equal the stored one **and** the one
        recomputed now (``sugestoes.impressao_vigente``: line amount, residuals
        of the reserved items, rule ``write_date``, engine version, policy
        hash). Independently of it, every residual is re-read under lock and
        the booking is rebuilt from it, so a stale suggestion can never
        unbalance anything.
        """
        enviada = self.d['sugestao_impressao']
        sugestao = self.sugestao
        if self.canal in CANAIS_SEM_CLIQUE and not (enviada and sugestao and sugestao.impressao):
            # Batch and automatic only ever confirm a current suggestion (audit A-1): without
            # its fingerprint there is nothing to compare, so nothing is applied.
            raise SugestaoMudou(self._(
                "A batch or automatic reconciliation only confirms the current suggestion of "
                "the line, and there is none to confirm. Open the line and reconcile it by hand."))
        if not enviada:
            return
        # Recomputed from the data re-read under lock (T9: same function as the engine).
        atual = sugestoes.impressao_vigente(self.env, sugestao) if sugestao else ''
        if enviada != atual or enviada != sugestao.impressao:
            raise SugestaoMudou(self._(
                "The suggestion for this line changed since you opened it (new items, a rule or "
                "a payment). Review the new proposal and confirm again."))

    def _resultado_vs_sugestao(self):
        sugestao = self.sugestao
        if not sugestao or sugestao.acao in (False, 'nenhuma'):
            return 'manual'
        d = self.d
        if sugestao.acao != d['acao']:
            return 'ajustou'
        alvo = (sugestao.dados or {}).get('alvo') or {}
        if d['acao'] == 'casar':
            sugeridos = set(sugestao.aml_ids.ids or alvo.get('aml_ids') or [])
            iguais = (set(d['aml_ids']) == sugeridos
                      and set(d['linhas_irmas']) == set(alvo.get('linhas_irmas') or []))
        elif d['acao'] == 'lancar':
            sugeridas = sorted(r.get('account_id') for r in alvo.get('rateio') or [])
            iguais = sorted(r['account_id'] for r in d['rateio']) == sugeridas
        elif d['acao'] == 'transferir':
            iguais = (d['journal_destino_id'] or None) == alvo.get('journal_destino_id') \
                and (d['linha_par_id'] or None) == alvo.get('linha_par_id')
        else:
            iguais = d['company_destino_id'] == alvo.get('company_destino_id')
        return 'aceitou' if iguais else 'ajustou'

    # ----------------------------------------------------------- casar
    def _amls_alvo(self):
        ids = self.d['aml_ids']
        if not ids:
            raise UserError(self._("Select at least one open item to match with the line."))
        if len(set(ids)) != len(ids):
            raise UserError(self._("The same open item was selected twice. Reload the line."))
        amls = self.env['account.move.line'].browse(ids).exists()
        if len(amls) != len(ids):
            raise UserError(self._(
                "One of the selected items no longer exists. Reload the line and choose again."))
        # sudo only to tell the user why, without reading foreign data.
        if any(c != self.company and c not in self.env.companies
               for c in amls.sudo().company_id):
            raise AccessError(self._(
                "One of the selected items belongs to a company that is not selected. Select "
                "it in the company switcher, or choose items of %(company)s.",
                company=self.company.display_name))
        validos = amls.filtered_domain(self.st_line._get_default_amls_matching_domain())
        if validos != amls:
            raise UserError(self._(
                "%(n)s selected item(s) can no longer be matched (already settled, not posted, "
                "or from another company). Reload the line and choose again.",
                n=len(amls - validos)))
        if any(aml.currency_id != self.currency for aml in amls):
            raise UserError(self._(
                "Items in a foreign currency are not matched by this screen yet. Match this "
                "line from Accounting."))
        for aml in amls:
            self._validar_conta(aml.account_id, self.st_line, self._("matched item"))
        return amls

    def _irmas(self):
        ids = [i for i in self.d['linhas_irmas'] if i != self.st_line.id]
        linhas = self.env['account.bank.statement.line']
        if not ids:
            return linhas
        if len(self.d['aml_ids']) != 1:
            raise UserError(self._(
                "Several bank lines can settle only one open item at a time. Select a single "
                "item."))
        if self.d['valores']:
            raise UserError(self._(
                "When several bank lines settle one item, each line is used in full: remove the "
                "amounts typed per item."))
        sinal = 1 if self.st_line.amount > 0 else -1
        for linha_id in ids:
            linha = self._linha_irma(linha_id, self._("grouped"))
            self._preparar_linha_extra(linha)
            if (1 if linha.amount > 0 else -1) != sinal:
                raise UserError(self._(
                    "The grouped bank lines must all be incoming or all outgoing. Remove the "
                    "line of %(date)s.", date=fields.Date.to_string(linha.date)))
            linhas |= linha
        return linhas

    def _planejar_casar(self, amls, irmas):
        d = self.d
        linha = self.st_line
        L = self._valor_liquidez(linha)
        sinal = 1 if L > 0 else -1
        if irmas:
            self._planejar_n1(amls, linha | irmas)
            return

        ordenados = amls.sorted(lambda a: (a.date_maturity or a.date, a.id))
        usado = {}
        for aml in ordenados:
            residual = aml.amount_residual
            if aml.id in d['valores']:
                valor = self._round(d['valores'][aml.id])
                if valor <= 0 or self.currency.compare_amounts(valor, abs(residual)) > 0:
                    raise UserError(self._(
                        "The amount typed for %(item)s must be greater than zero and at most "
                        "its open amount.", item=aml.move_id.display_name))
                usado[aml.id] = valor if residual > 0 else -valor
            else:
                usado[aml.id] = residual
        if set(d['valores']) - set(amls.ids):
            raise UserError(self._(
                "An amount was typed for an item that is not selected. Select the item or "
                "clear its amount."))

        liquido = self._round(sum(usado.values()))
        if self._zero(liquido) or (liquido > 0) != (L > 0):
            raise UserError(self._(
                "The selected items go in the opposite direction of the bank line (e.g. bills "
                "for money received). Choose items that this line pays or receives."))
        A, R = abs(L), abs(liquido)
        delta = self._round(A - R)
        modo = d['modo'] if not self._zero(delta) else None

        if modo == 'parcial':
            if delta > 0 or d['valores'] or any((usado[a.id] > 0) != (L > 0) for a in amls):
                raise UserError(self._(
                    "A partial payment applies when the bank amount is smaller than the "
                    "selected items. Check the selection or choose another way to treat the "
                    "difference."))
            restante = A
            for aml in ordenados:
                parte = min(abs(usado[aml.id]), restante)
                if self._zero(parte):
                    raise UserError(self._(
                        "%(item)s would receive nothing from this line. Remove it from the "
                        "selection.", item=aml.move_id.display_name))
                usado[aml.id] = sinal * self._round(parte)
                restante = self._round(restante - parte)
            delta = 0.0
        elif modo is None and not self._zero(delta):
            raise UserError(self._(
                "The bank amount (%(banco)s) and the selected items (%(itens)s) differ by "
                "%(dif)s. Choose how to treat the difference (write-off, partial payment or "
                "advance) or change the selection.",
                banco=self._fmt(A), itens=self._fmt(R), dif=self._fmt(abs(delta))))

        parceiros = amls.partner_id
        parceiro_linha = self._parceiro(d['partner_id']) or (
            parceiros if len(parceiros) == 1 else self.env['res.partner'])
        specs = []
        for aml in ordenados:
            specs.append(self._spec(aml.account_id, -usado[aml.id], parceiro=aml.partner_id,
                                    nome=linha.payment_ref))
            self.pares.append((0, len(specs) - 1, aml))
            self.esperado[aml.id] = self._round(aml.amount_residual - usado[aml.id])

        if modo in ('baixar', 'adiantamento'):
            specs.append(self._spec_diferenca(linha, L, specs, delta, R, modo, parceiro_linha))
        self._adicionar_plano(linha, specs, parceiro_linha)

    def _planejar_n1(self, amls, linhas):
        """N:1 — several bank lines of the same direction settle one item (§3.3 L5)."""
        aml = amls
        residual = aml.amount_residual
        total = self._round(sum(self._valor_liquidez(linha) for linha in linhas))
        if (total > 0) != (residual > 0):
            raise UserError(self._(
                "The item goes in the opposite direction of the bank lines. Choose an item "
                "these lines pay or receive."))
        comparacao = self.currency.compare_amounts(abs(total), abs(residual))
        if comparacao > 0:
            raise UserError(self._(
                "Together the bank lines (%(banco)s) exceed the open amount of %(item)s "
                "(%(aberto)s). Remove a line from the group.",
                banco=self._fmt(abs(total)), item=aml.move_id.display_name,
                aberto=self._fmt(abs(residual))))
        if comparacao < 0 and self.d['modo'] != 'parcial':
            raise UserError(self._(
                "Together the bank lines (%(banco)s) do not cover %(item)s (%(aberto)s). Add "
                "the missing line or choose a partial payment.",
                banco=self._fmt(abs(total)), item=aml.move_id.display_name,
                aberto=self._fmt(abs(residual))))
        parceiro = self._parceiro(self.d['partner_id']) or aml.partner_id
        for linha in linhas.sorted(lambda l: (l.date, l.id)):
            _exigir_forma_padrao(self.env, linha)
            L = self._valor_liquidez(linha)
            spec = self._spec(aml.account_id, -L, parceiro=aml.partner_id, nome=linha.payment_ref)
            idx = self._adicionar_plano(linha, [spec], parceiro)
            self.pares.append((idx, 0, aml))
        self.esperado[aml.id] = self._round(residual - total)

    def _spec_diferenca(self, linha, L, specs, delta, base, modo, parceiro):
        company = self.company
        balance = self._round(-(L + sum(s['balance'] for s in specs)))
        if modo == 'adiantamento':
            if delta < 0:
                raise UserError(self._(
                    "An advance applies when the bank amount is larger than the selected items. "
                    "Choose another way to treat the difference."))
            if not parceiro:
                raise UserError(self._(
                    "An advance needs a partner. Choose the partner who paid (or was paid) in "
                    "advance."))
            pc = parceiro.with_company(company)
            conta = pc.property_account_receivable_id if L > 0 else pc.property_account_payable_id
            if not conta:
                raise UserError(self._(
                    "%(partner)s has no receivable/payable account in %(company)s. Set it on "
                    "the partner and try again.", partner=parceiro.display_name,
                    company=company.display_name))
            self.diferenca, self.diferenca_conta = delta, conta
            return self._spec(self._validar_conta(conta, linha, self._("advance")), balance,
                              parceiro=parceiro, nome=linha.payment_ref)

        # baixar
        configuradas = _contas_diferenca_configuradas(company)
        if self.d['diferenca_account_id']:
            conta = self.env['account.account'].browse(self.d['diferenca_account_id']).exists()
            if conta and conta not in configuradas:
                if not _e_gestor(self.env):
                    raise AccessError(self._(
                        "Only the difference accounts configured for %(company)s can be used "
                        "for a write-off. Choose one of them, or ask a Manager.",
                        company=company.display_name))
                self.revisar.append(self._(
                    "Difference written off to %(conta)s, which is not a configured difference "
                    "account.", conta=conta.display_name))
        else:
            conta = _conta_diferenca_padrao(company, L, delta)
        if not conta:
            raise UserError(self._(
                "No account is configured for this difference in %(company)s. A Manager can set "
                "the difference accounts in Settings › Accounting › Bank reconciliation; "
                "meanwhile choose a partial payment.", company=company.display_name))
        if _diferenca_material(company, delta, base):
            if not _e_gestor(self.env):
                raise AccessError(self._(
                    "The difference of %(dif)s is above the company's limit: only a Manager can "
                    "write it off. Leave it as a partial payment or ask a Manager.",
                    dif=self._fmt(abs(delta))))
            if not self.d['justificativa']:
                raise UserError(self._(
                    "Writing off a difference of %(dif)s needs a justification. Type why the "
                    "difference is accepted.", dif=self._fmt(abs(delta))))
            self.revisar.append(self._(
                "Material difference of %(dif)s written off.", dif=self._fmt(abs(delta))))
        self.diferenca, self.diferenca_conta = delta, conta
        conta = self._validar_conta(conta, linha, self._("difference"))
        # CONC12: the write-off line is a nature line — product from the account; a bank fee
        # or interest without partner takes the bank.
        produto = preencher.produto(conta, company, L < 0)
        parceiro = parceiro or preencher.parceiro(conta, linha.journal_id)
        return self._spec(conta, balance, parceiro=parceiro, produto=produto,
                          nome=self._nome_diferenca(linha, conta))

    def _nome_diferenca(self, linha, conta):
        """2611 (owner): the write-off line says where it came from — the nature of the
        difference, the bank text and the documents settled (up to 5), e.g. "Interest and late
        fees paid — PIX ENVIADO POSTO SERAFIM · NF-e 80580, NF-e 80581 …". The why is in the note
        (chatter of the same entry)."""
        from .simulacao import _rotulos_natureza
        rotulos = _rotulos_natureza(self.env)
        natureza = next((rotulos[nat] for nat, campo in contexto.CONTAS_DIFERENCA
                         if self.company[campo] == conta and nat in rotulos), '')
        docs = self.env['account.move.line'].browse(self.d['aml_ids']).exists().move_id
        nomes = [m.ref or m.name for m in docs[:5]]
        partes = [p for p in (natureza, linha.payment_ref or '') if p]
        nome = ' — '.join(partes)
        if nomes:
            nome += ' · ' + ', '.join(nomes) + (' …' if len(docs) > 5 else '')
        return nome[:256] or linha.payment_ref

    # ----------------------------------------------------------- lancar
    def _planejar_lancar(self):
        d = self.d
        linha = self.st_line
        if not d['rateio']:
            raise UserError(self._("Choose the account to post the line to."))
        L = self._valor_liquidez(linha)
        sinal = 1 if L > 0 else -1
        parceiro_padrao = self._parceiro(d['partner_id'])
        regra = self.env['account.reconcile.model']
        if self.resultado == 'aceitou' and self.sugestao.regra_id:
            regra = self.sugestao.regra_id
        self.regra = regra
        encargos = preencher.contas_encargo(self.company)
        specs = []
        for item in d['rateio']:
            if not item['account_id']:
                raise UserError(self._("Every split line needs an account."))
            if item['valor'] <= 0:
                raise UserError(self._(
                    "Split amounts are positive (the direction comes from the bank line). "
                    "Correct the amount of %(rotulo)s.", rotulo=item['rotulo'] or '-'))
            conta = self._validar_conta(self.env['account.account'].browse(item['account_id']),
                                        linha, self._("split"))
            validar_analitica(self.env, self.company, item['analytic_distribution'])
            produto = validar_produto(self.env, self.company, item['product_id'])
            if produto:
                aviso = aviso_produto_conta(self.env, self.company, produto, conta, L < 0)
                if aviso:
                    self.revisar.append(aviso)
            else:
                # CONC12: the common case fills itself — the product comes from the account.
                produto = preencher.produto(conta, self.company, L < 0)
            parceiro = self._parceiro(item['partner_id']) or parceiro_padrao or linha.partner_id \
                or preencher.parceiro(conta, linha.journal_id, encargos)
            specs.append(self._spec(conta, -sinal * item['valor'], parceiro=parceiro,
                                    nome=item['rotulo'] or linha.payment_ref,
                                    analitico=item['analytic_distribution'], produto=produto,
                                    regra=regra))
        resto = self._round(-(L + sum(s['balance'] for s in specs)))
        if abs(resto) > self.currency.rounding * len(specs) + 1e-9:
            raise UserError(self._(
                "The split adds up to %(soma)s but the bank line is %(banco)s. Adjust the "
                "amounts so that nothing is left over.",
                soma=self._fmt(abs(sum(s['balance'] for s in specs))), banco=self._fmt(abs(L))))
        # The last line absorbs the rounding (currency.round), never a real gap.
        specs[-1]['balance'] = self._round(specs[-1]['balance'] + resto)
        parceiro_liquidez = parceiro_padrao or (
            specs[0]['parceiro'] if len(specs) == 1 else self.env['res.partner'])
        self._adicionar_plano(linha, specs, parceiro_liquidez)

    # ------------------------------------------------------- transferir
    def _alvos_transferencia(self):
        d = self.d
        company = self.company
        conta = company.transfer_account_id
        if not conta:
            raise UserError(self._(
                "%(company)s has no internal transfer account. Set it in Settings › Accounting "
                "(Default accounts), then try again.", company=company.display_name))
        self.conta_transferencia = conta
        Linha = self.env['account.bank.statement.line']
        par = Linha
        if d['linha_par_id'] and d['aml_ids']:
            raise UserError(self._(
                "Choose either the other bank line or an open transfer item, not both."))
        if d['linha_par_id']:
            par = self._linha_irma(d['linha_par_id'], self._("other side"))
            if par.journal_id == self.st_line.journal_id:
                raise UserError(self._(
                    "Both sides of a transfer are in the same bank account. Choose the line of "
                    "the other account."))
            self._preparar_linha_extra(par)
        journal = self.env['account.journal']
        if d['journal_destino_id']:
            journal = journal.browse(d['journal_destino_id']).exists()
            if not journal or journal.company_id != company or journal.type not in ('bank', 'cash') \
                    or journal == self.st_line.journal_id:
                raise UserError(self._(
                    "Choose another bank or cash account of %(company)s as the destination of "
                    "the transfer.", company=company.display_name))
            if par and par.journal_id != journal:
                raise UserError(self._(
                    "The other bank line is not in the destination account. Reload the line."))
        elif not par and not d['aml_ids']:
            raise UserError(self._("Choose the bank account on the other side of the transfer."))
        self.journal_destino = journal or par.journal_id
        amls = self.env['account.move.line']
        if d['aml_ids']:
            amls = amls.browse(d['aml_ids']).exists()
            if len(amls) != len(set(d['aml_ids'])) or any(
                    a.account_id != conta or a.company_id != company or a.parent_state != 'posted'
                    for a in amls):
                raise UserError(self._(
                    "The open transfer item no longer exists or is not on the internal transfer "
                    "account. Reload the line."))
        return amls, par

    def _planejar_transferencia(self, amls, par):
        conta = self.conta_transferencia
        linha = self.st_line
        L = self._valor_liquidez(linha)
        idx = self._adicionar_plano(linha, [self._spec(conta, -L, nome=linha.payment_ref)], None)
        if par:
            _exigir_forma_padrao(self.env, par)
            Lp = self._valor_liquidez(par)
            if self.currency.compare_amounts(Lp, -L) != 0:
                raise UserError(self._(
                    "The two sides of the transfer have different amounts (%(a)s and %(b)s). "
                    "Choose the matching line.", a=self._fmt(L), b=self._fmt(Lp)))
            idx_par = self._adicionar_plano(par, [self._spec(conta, -Lp, nome=par.payment_ref)],
                                            None)
            self.pares.append((idx, 0, (idx_par, 0)))
            self.mensagem = self._("Transfer recorded on both bank accounts.")
        elif amls:
            aberto = self._round(sum(amls.mapped('amount_residual')))
            if self.currency.compare_amounts(aberto, L) != 0:
                raise UserError(self._(
                    "The open transfer item (%(aberto)s) does not match the bank line "
                    "(%(banco)s). Choose the matching item.",
                    aberto=self._fmt(aberto), banco=self._fmt(L)))
            for aml in amls:
                self.pares.append((idx, 0, aml))
                self.esperado[aml.id] = 0.0
            self.mensagem = self._("Transfer matched with its other side.")
        else:
            self.mensagem = self._(
                "Transfer recorded. It stays open on the internal transfer account until the "
                "other side arrives.")

    # ----------------------------------------------------- intercompany
    def _par_empresa(self, env, origem, destino):
        par = env['gzc.par.empresa'].search([
            ('company_id', '=', origem.id), ('company_par_id', '=', destino.id),
            ('active', '=', True)], limit=1)
        if not par:
            raise UserError(self._(
                "There is no active intercompany pair %(a)s → %(b)s. A Manager can create it in "
                "Settings › Accounting › Bank reconciliation (with the intercompany account of "
                "each company).", a=origem.display_name, b=destino.display_name))
        return par

    def _planejar_intercompany(self):
        d = self.d
        linha = self.st_line
        # sudo: only to read the other company's name for messages; nothing is written with it.
        destino = self.env['res.company'].sudo().browse(d['company_destino_id']).exists()
        if not destino or destino.id == self.company.id:
            raise UserError(self._("Choose the other group company of this transfer."))
        par_ab = self._par_empresa(self.env, self.company, destino)
        L = self._valor_liquidez(linha)
        conta_a = self._validar_conta(par_ab.account_id, linha, self._("intercompany"))
        spec = self._spec(conta_a, -L, parceiro=par_ab.partner_id, nome=linha.payment_ref)
        parceiro_liq = par_ab.partner_id if not linha.partner_id else None
        self._adicionar_plano(linha, [spec], parceiro_liq)
        if not d['linha_par_id']:
            self.mensagem = self._(
                "Transfer to %(b)s recorded in %(a)s. The other side is matched when the %(b)s "
                "statement arrives.", a=self.company.display_name, b=destino.display_name)
            return
        # The other side: validated read-only (sudo), booked only with the user's own access.
        linha_b_su = self.env['account.bank.statement.line'].sudo().browse(
            d['linha_par_id']).exists()
        if not linha_b_su or linha_b_su.company_id != destino:
            raise UserError(self._(
                "The other bank line is not a line of %(b)s. Reload the line.",
                b=destino.display_name))
        if self.currency.compare_amounts(linha_b_su.amount, -L) != 0 \
                or linha_b_su.currency_id != self.currency:
            raise UserError(self._(
                "The two sides of the transfer have different amounts. Choose the matching line "
                "of %(b)s.", b=destino.display_name))
        if not _tem_empresa(self.env, destino):
            self.vinculo_par = (linha, linha_b_su.id)
            self.mensagem = self._(
                "Side %(a)s recorded; it waits for its pair. You have no access to %(b)s: ask a "
                "Manager or a user of %(b)s to reconcile the other side.",
                a=self.company.display_name, b=destino.display_name)
            return
        env_b = linha.with_company(destino).env
        linha_b = linha_b_su.with_env(env_b)
        _travar(env_b, linha_b)
        linha_b.invalidate_recordset()
        _exigir_aberta(env_b, linha_b)
        _exigir_periodo_aberto(env_b, linha_b)
        _exigir_moeda_empresa(env_b, linha_b)
        _exigir_forma_padrao(env_b, linha_b)
        par_ba = self._par_empresa(env_b, destino, self.company)
        Lb = self._valor_liquidez(linha_b)
        conta_b = self._validar_conta(par_ba.account_id.with_env(env_b), linha_b,
                                      self._("intercompany"))
        spec_b = self._spec(conta_b, -Lb, parceiro=par_ba.partner_id.with_env(env_b),
                            nome=linha_b.payment_ref)
        self._adicionar_plano(linha_b, [spec_b],
                              par_ba.partner_id if not linha_b.partner_id else None)
        self.vinculo_par = (linha, linha_b)
        self.mensagem = self._("Transfer recorded in %(a)s and %(b)s.",
                               a=self.company.display_name, b=destino.display_name)

    # ------------------------------------------------------------ policy
    def _politica(self):
        """Policy violations: the decision is applied but goes to the Manager's review queue."""
        company = self.company
        if self.canal in CANAIS_SEM_CLIQUE:
            if self.currency.compare_amounts(abs(self.st_line.amount), company.gzc_teto_pronto) > 0:
                self.revisar.append(self._(
                    "Applied without a click above the Ready ceiling of %(teto)s.",
                    teto=self._fmt(company.gzc_teto_pronto)))
            if not self.sugestao or self.sugestao.exibicao != 'pronto':
                self.revisar.append(self._("Applied without a click on a line that was not Ready."))

    # ----------------------------------------------------------- booking
    def _valor_liquidez(self, linha):
        liquidez, _transitoria = _exigir_forma_padrao(linha.env, linha)
        return liquidez.balance

    def _adicionar_plano(self, linha, specs, parceiro_liquidez):
        self.planos.append({'linha': linha, 'specs': specs,
                            'parceiro_liquidez': parceiro_liquidez or None})
        return len(self.planos) - 1

    def _gravar(self, plano):
        """ONE write on the line's move: suspense → 1st counterpart, others created (§3.7.5)."""
        linha, specs = plano['linha'], plano['specs']
        move = linha.move_id
        liquidez, transitoria = _exigir_forma_padrao(linha.env, linha)
        currency = linha.company_id.currency_id
        soma = currency.round(liquidez.balance + sum(s['balance'] for s in specs))
        if not currency.is_zero(soma):
            _logger.error("gzc aplicar: unbalanced plan for line %s (move %s)", linha.id, move.id)
            raise UserError(self._(
                "The reconciliation could not be balanced, so nothing was saved. Reload the "
                "line and try again; if it happens again, tell your Manager."))
        comandos = []
        parceiro = plano['parceiro_liquidez']
        if parceiro and liquidez.partner_id != parceiro:
            comandos.append(Command.update(liquidez.id, {'partner_id': parceiro.id}))
        for i, spec in enumerate(specs):
            vals = linha._prepare_move_line_default_vals(counterpart_account_id=spec['conta'].id)[1]
            for chave in ('debit', 'credit', 'move_id'):
                vals.pop(chave, None)
            vals.update({
                'account_id': spec['conta'].id,
                'partner_id': spec['parceiro'].id or False,
                'name': spec['nome'] or linha.payment_ref,
                'currency_id': currency.id,
                'balance': spec['balance'],
                'amount_currency': spec['balance'],
                # Always explicit: never inherit an analytic distribution model by accident.
                'analytic_distribution': spec['analitico'] or {},
                'product_id': spec['produto'].id or False,
                'reconcile_model_id': spec['regra'].id or False,
            })
            vals.update(spec.get('extra') or {})
            comandos.append(Command.update(transitoria.id, vals) if i == 0
                            else Command.create(vals))
        ids_antes = set(move.line_ids.ids)
        estado_antes = move.state
        move.with_context(skip_readonly_check=True).write({'line_ids': comandos})
        novas = move.line_ids.browse(sorted(set(move.line_ids.ids) - ids_antes))
        linhas = [transitoria] + list(novas)
        if len(linhas) != len(specs) or move.state != estado_antes:
            _logger.error("gzc aplicar: unexpected lines after write on move %s", move.id)
            raise UserError(self._(
                "The journal entry of the bank line changed unexpectedly, so nothing was saved. "
                "Reload the line and try again."))
        return {'linhas': linhas, 'liquidez_id': liquidez.id, 'balance_liquidez': liquidez.balance,
                'estado': estado_antes}

    def _conciliar(self, gravadas):
        """One reconcile() per pair, always inside one company (§3.7.6/7)."""
        for idx, spec_idx, alvo in self.pares:
            nova = gravadas[idx]['linhas'][spec_idx]
            if isinstance(alvo, tuple):
                alvo = gravadas[alvo[0]]['linhas'][alvo[1]]
            if nova.company_id.root_id != alvo.company_id.root_id:
                raise UserError(self._(
                    "Items of different companies cannot be reconciled together. Use an "
                    "intercompany transfer."))
            (nova | alvo).reconcile()

    def _vincular_par(self):
        if not self.vinculo_par:
            return
        linha_a, linha_b = self.vinculo_par
        if isinstance(linha_b, int):
            # No access to B: link only side A (B is never written without access).
            linha_a.write({'gzc_linha_par_id': linha_b})
            return
        linha_a.write({'gzc_linha_par_id': linha_b.id})
        linha_b.write({'gzc_linha_par_id': linha_a.id})

    def _pos_condicao(self, gravadas):
        """§3.7.9: bank moved once, move still posted, line reconciled, items as expected."""
        for plano, gravada in zip(self.planos, gravadas):
            linha = plano['linha']
            currency = linha.company_id.currency_id
            linha.invalidate_recordset(['is_reconciled', 'amount_residual'])
            liquidez, transitoria, _outras = linha._seek_for_lines()
            erro = None
            if len(liquidez) != 1 or liquidez.id != gravada['liquidez_id'] or \
                    currency.compare_amounts(liquidez.balance, gravada['balance_liquidez']) != 0:
                erro = 'liquidity'
            elif linha.move_id.state != gravada['estado']:
                erro = 'state'
            elif transitoria or not linha.is_reconciled:
                erro = 'not reconciled'
            if erro:
                _logger.error("gzc aplicar: post-condition '%s' failed for line %s", erro, linha.id)
                raise UserError(self._(
                    "The reconciliation did not close the bank line, so nothing was saved. "
                    "Reload the line and try again; if it happens again, tell your Manager."))
        amls = self.env['account.move.line'].browse(list(self.esperado))
        amls.invalidate_recordset(['amount_residual', 'reconciled'])
        for aml in amls:
            if self.currency.compare_amounts(aml.amount_residual, self.esperado[aml.id]) != 0:
                _logger.error("gzc aplicar: post-condition 'residual' failed for item %s", aml.id)
                raise UserError(self._(
                    "An open item was not settled as planned, so nothing was saved. Reload the "
                    "line and try again; if it happens again, tell your Manager."))

    # ------------------------------------------------------------- audit
    def _sugestao_json(self):
        sugestao = self.sugestao
        if not sugestao:
            return {}
        dados = sugestao.dados or {}
        return {
            'id': sugestao.id, 'acao': sugestao.acao, 'faixa': sugestao.faixa_motor,
            'exibicao': sugestao.exibicao, 'camada': sugestao.camada,
            'aml_ids': sugestao.aml_ids.ids, 'alvo': dados.get('alvo'),
            'evidencias': dados.get('evidencias'),
            'regra_id': sugestao.regra_id.id or None,
            'regra_write_date': fields.Datetime.to_string(sugestao.regra_id.write_date)
            if sugestao.regra_id else None,
            'padrao_id': sugestao.padrao_id.id or None,
            'versao_motor': sugestao.versao_motor, 'impressao': sugestao.impressao,
        }

    def _auditar(self, gravadas):
        d = self.d
        acao = d['acao']
        user = self.env.user
        motivo_revisar = ' '.join(self.revisar) or False
        sugestao_json = self._sugestao_json()
        rateio_json = {
            'acao': acao, 'aml_ids': d['aml_ids'], 'valores': {str(k): v for k, v in
                                                                d['valores'].items()},
            'linhas_irmas': d['linhas_irmas'], 'rateio': d['rateio'], 'modo': d['modo'],
            'journal_destino_id': d['journal_destino_id'],
            'company_destino_id': d['company_destino_id'], 'linha_par_id': d['linha_par_id'],
        }
        from . import versoes
        decisoes = self.env['gzc.decisao']
        regra_txt = (self._(" · rule %(regra)s", regra=self.regra.name) if self.regra else '')
        for indice, (plano, gravada) in enumerate(zip(self.planos, gravadas)):
            linha = plano['linha']
            principal = indice == 0
            vals = {
                'statement_line_id': linha.id,
                'company_id': linha.company_id.id,
                'journal_id': linha.journal_id.id,
                'acao': acao,
                'aml_ids': [Command.set(d['aml_ids'] if acao in ('casar', 'transferir') else [])],
                'rateio_json': rateio_json,
                'valor': linha.amount,
                'diferenca': self.diferenca if principal else 0.0,
                'diferenca_account_id': self.diferenca_conta.id if principal else False,
                'move_ids': [Command.set([linha.move_id.id])],
                'sugestao_json': sugestao_json if principal else {},
                'regra_id': self.sugestao.regra_id.id if self.sugestao and principal else False,
                'faixa': self.sugestao.faixa_motor if self.sugestao and principal else False,
                'exibicao': self.sugestao.exibicao if self.sugestao and principal else False,
                'resultado': self.resultado,
                'canal': self.canal,
                'chave': self.chave,
                'lote_id': self.lote.id if self.lote and linha.company_id == self.lote.company_id
                else False,
                'justificativa': d['justificativa'] or False,
                'revisar': bool(self.revisar),
                'motivo_revisar': motivo_revisar,
                'gravado_json': versoes.snapshot(linha),
            }
            decisao = auditoria.registrar_decisao(linha.env, **vals)
            decisoes |= decisao
            aprendizado.registrar(linha.env, decisao, 'aplicou')
            linha.move_id.message_post(
                body=self._("Reconciled by %(user)s%(regra)s. Undo it in the Reconcile screen.",
                            user=user.name, regra=regra_txt),
                message_type='comment', subtype_xmlid='mail.mt_note')
            if d['nota']:
                self._postar_nota(linha, principal)
            consumidos = linha.env['account.move.line'].browse(
                sorted(set(self.esperado) | set(d['aml_ids'])))
            _liberar_reservas(linha.env, [linha], consumidos)
        return decisoes

    def _fmt(self, valor):
        return _formatar(self.env, valor, self.currency)

    def _postar_nota(self, linha, principal):
        """2611 (owner): the note typed under the panel goes to the chatter — of the bank line's
        entry and, once (main line), of every document it settled or that the transfer met, so
        whoever opens the invoice later finds the why. Plain text (escaped, line breaks kept)."""
        nota = plaintext2html(self.d['nota'])
        cabecalho = self._("Note from %(user)s on the reconciliation:", user=self.env.user.name)
        linha.move_id.message_post(body=Markup('<p>%s</p>%s') % (cabecalho, nota),
                                   message_type='comment', subtype_xmlid='mail.mt_note')
        if not principal or self.d['acao'] not in ('casar', 'transferir'):
            return
        documentos = self.env['account.move.line'].browse(self.d['aml_ids']).exists().move_id
        documentos -= linha.move_id
        origem = self._("Settled by the bank line of %(data)s (%(valor)s, %(diario)s) — note from "
                        "%(user)s:", data=linha.date.strftime('%d/%m/%Y'),
                        valor=self._fmt(linha.amount), diario=linha.journal_id.display_name,
                        user=self.env.user.name)
        for documento in documentos:
            documento.message_post(body=Markup('<p>%s</p>%s') % (origem, nota),
                                   message_type='comment', subtype_xmlid='mail.mt_note')


def _formatar(env, valor, currency):
    return formatLang(env, valor, currency_obj=currency)


def _resultado(env, decisao, repetida):
    """Result dict of an already recorded click (same key): nothing is written again."""
    decisoes = env['gzc.decisao'].search([('chave', '=', decisao.chave),
                                          ('resultado', '=', decisao.resultado)], order='id')
    return {
        'ok': True,
        'repetida': repetida,
        'decisao_id': decisao.id,
        'decisao_ids': decisoes.ids,
        'move_id': decisao.statement_line_id.move_id.id,
        'move_ids': decisoes.statement_line_id.move_id.ids,
        'linha_ids': decisoes.statement_line_id.ids,
        'revisar': decisao.revisar,
        'mensagem': env._("This reconciliation was already recorded."),
    }


def _liberar_reservas(env, linhas, amls):
    """After booking/undoing (§3.5 "Após gravar").

    The line's own suggestion is obsolete: it is removed, which frees its
    reservation. Suggestions of other lines that reserved the consumed items
    are recalculated by the suggestion job (T9), triggered here: the
    reconciliation moved the company watermark forward, so the job picks
    them up. The job runs after the commit, outside this transaction.
    """
    Sugestao = env['gzc.sugestao']
    if linhas:
        sugestoes.remover(env, env['account.bank.statement.line'].browse(
            [linha.id for linha in linhas]))
    cron = env.ref('gz_conciliacao.gzc_cron_sugerir_pendentes', raise_if_not_found=False)
    if cron and (linhas or (amls and Sugestao.search_count([('aml_ids', 'in', amls.ids)],
                                                           limit=1))):
        cron.sudo()._trigger()


# =============================================================================
# Undo
# =============================================================================

def _versao_raiz(original):
    """The apply a chain of corrections started from (``original`` when it is not one)."""
    vistas = set()
    while original and original.resultado == 'corrigida' and original.id not in vistas:
        vistas.add(original.id)
        original = original.decisao_anterior_id
    return original


def _desfazer_linha(env, linha, motivo, chave, canal, lote, gestor, livre=True, total=False):
    """Undo one line (and its intercompany pair); returns the ``desfeita`` decisions."""
    from . import versoes
    _liquidez, _transitoria, outras = linha._seek_for_lines()
    if not linha.is_reconciled and not outras:
        raise UserError(env._(
            "This line is not reconciled, so there is nothing to undo. Reload the queue."))
    original = _ultima_decisao_efetiva(env, linha)
    # CONC12 (finding 10): the day is the branch's, and the refusal says who and when.
    versoes.exigir_autoria(env, linha, original, livre, env._("undo"))
    raiz = original
    if total and original and original.resultado == 'corrigida':
        # Undoing everything undoes the booking itself: its author (or a Manager) too.
        raiz = _versao_raiz(original)
        if raiz != original:
            versoes.exigir_autoria(env, linha, raiz, livre, env._("undo"))
    _exigir_periodo_desfazer(env, linha)
    if not total and original and original.resultado == 'corrigida':
        # One button: undoing a correction goes back to the previous version.
        _travar(env, linha)
        linha.invalidate_recordset()
        return versoes.voltar_versao(env, linha, original, motivo, chave, canal, lote)

    # Intercompany pair: undone on both sides, or not at all.
    par_id = linha.gzc_linha_par_id.id
    par = env['account.bank.statement.line']
    if par_id:
        par_su = linha.gzc_linha_par_id.sudo()
        destino = par_su.company_id
        if par_su.is_reconciled:
            if not _tem_empresa(env, destino):
                raise AccessError(env._(
                    "This transfer was also recorded in %(b)s, and you have no access to "
                    "%(b)s. Ask a Manager with access to both companies to undo it.",
                    b=destino.display_name))
            par = par_su.with_env(env).with_company(destino)
            _exigir_periodo_desfazer(par.env, par)
    linhas = linha | par
    _travar(env, linha)
    if par:
        _travar(par.env, par)
    linhas.invalidate_recordset()

    decisoes = env['gzc.decisao']
    for alvo in (linha, par):
        if not alvo:
            continue
        aenv = alvo.env
        anterior = raiz if alvo == linha else _ultima_decisao_efetiva(aenv, alvo)
        amls_antes = alvo.move_id.line_ids.matched_debit_ids.debit_move_id \
            | alvo.move_id.line_ids.matched_credit_ids.credit_move_id
        alvo.action_undo_reconciliation()
        if alvo.gzc_completar_dispensa:
            alvo.gzc_completar_dispensa = False   # back to pending: the dismissal no longer holds
        decisao = auditoria.registrar_decisao(
            aenv,
            statement_line_id=alvo.id,
            company_id=alvo.company_id.id,
            journal_id=alvo.journal_id.id,
            acao=anterior.acao if anterior else 'nenhuma',
            aml_ids=[Command.set(anterior.aml_ids.ids if anterior else [])],
            valor=alvo.amount,
            move_ids=[Command.set([alvo.move_id.id])],
            resultado='desfeita',
            canal=canal,
            chave=chave,
            lote_id=lote.id if lote and lote.company_id == alvo.company_id else False,
            decisao_desfeita_id=anterior.id or False,
            justificativa=motivo,
        )
        decisoes |= decisao
        aprendizado.registrar(aenv, decisao, 'desfez')
        alvo.move_id.message_post(
            body=env._("Reconciliation undone by %(user)s: %(motivo)s",
                       user=env.user.name, motivo=motivo),
            message_type='comment', subtype_xmlid='mail.mt_note')
        _liberar_reservas(aenv, [alvo], amls_antes)
    # Clear the pairing on BOTH sides (T3 pending item), with each side's own access.
    if par_id:
        linha.write({'gzc_linha_par_id': False})
        if par:
            par.write({'gzc_linha_par_id': False})
        else:
            outro = env['account.bank.statement.line'].sudo().browse(par_id)
            if outro.gzc_linha_par_id == linha and _tem_empresa(env, outro.company_id):
                outro.with_env(env).with_company(outro.company_id).write(
                    {'gzc_linha_par_id': False})
    return decisoes


def _exigir_periodo_desfazer(env, linha):
    violacoes = _violacoes_periodo(linha.company_id, linha.date)
    if violacoes:
        raise UserError(env._(
            "The bank line of %(date)s is in a locked period (%(locks)s): its reconciliation "
            "cannot be undone. Ask a Manager to move the lock date first.",
            date=fields.Date.to_string(linha.date),
            locks=env['res.company']._format_lock_dates(violacoes)))
