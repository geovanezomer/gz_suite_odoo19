# -*- coding: utf-8 -*-
"""Audit trail of the reconciliation (decisao_admin §2.2 ``gzc.decisao``/``gzc.lote``, V10).

Owner: T6 (``registrar_decisao`` and batch creation). T13 adds the metrics
and the circuit breaker to this same file later.

Every apply/undo, whatever the channel, goes through :func:`registrar_decisao`
so ``gzc.decisao`` stays the single source of the metrics.
"""
import json as _json

from psycopg2 import errors as _pg_errors

from odoo.exceptions import AccessError, ConcurrencyError, UserError
from odoo.tools import SQL

from ..motor import VERSAO_MOTOR

#: Context used to create audit records: no "created" chatter message, no tracking.
_CONTEXTO_SILENCIOSO = {'mail_create_nolog': True, 'mail_create_nosubscribe': True,
                        'mail_notrack': True, 'tracking_disable': True}

#: Channels a decision of this module can be recorded in (``legado`` only by the migration
#: of the bridge, which writes the rows itself at install time).
CANAIS_REGISTRO = ('ui', 'lote', 'auto', 'mcp', 'importacao')
_GRUPO_OPERADOR = 'gz_conciliacao.group_gzc_operador'
_GRUPO_GESTOR = 'gz_conciliacao.group_gzc_gestor'


def _exigir_canal(env, canal):
    if canal not in CANAIS_REGISTRO:
        raise UserError(env._("Unknown reconciliation channel %(canal)s. Reload the screen and "
                              "try again.", canal=canal))
    if env.su:
        return
    if not env.user.has_group(_GRUPO_OPERADOR):
        raise AccessError(env._(
            "Reconciling bank lines needs the Reconciliation Operator role. Ask a Manager to "
            "grant it to you."))
    if canal == 'auto' and not env.user.has_group(_GRUPO_GESTOR):
        raise AccessError(env._(
            "Running the automatic rules needs the Reconciliation Manager role. Ask a "
            "Manager."))


def _repetido(env):
    return ConcurrencyError(env._(
        "This reconciliation is already being saved (the same click arrived twice). Reload the "
        "line in a moment: it shows as reconciled once the first request finishes."))


def registrar_decisao(env, **vals):
    """Create one ``gzc.decisao`` (immutable afterwards) and return it (bound to ``env``).

    ``vals`` are the model fields (``statement_line_id``, ``acao``,
    ``resultado``, ``canal``, ``chave`` ...). ``company_id``/``journal_id``
    are filled from the statement line by the model; ``versao_motor``
    defaults to the current engine version.

    Audit trail integrity (finding A-2, V25): nobody creates decisions directly — the ACL
    gives Operators and Managers read access only. This service, called by the kernel after
    it booked the decision, writes the row as superuser with ``user_id`` forced to the real
    user of the session (``env.uid``, whatever ``vals`` say) and a validated channel
    (``auto`` only for a Manager or the scheduled job).

    A concurrent request with the same ``(line, key)`` (unique index) becomes a
    ``ConcurrencyError``: the RPC layer retries it and the retry answers ``repetida``.
    """
    _exigir_canal(env, vals.get('canal'))
    vals['user_id'] = env.uid
    vals.setdefault('versao_motor', VERSAO_MOTOR)
    Decisao = env['gzc.decisao'].sudo().with_context(**_CONTEXTO_SILENCIOSO)
    try:
        with env.cr.savepoint():
            decisao = Decisao.create(vals)
    except _pg_errors.UniqueViolation:
        raise _repetido(env) from None
    return decisao.with_env(env)


def _esperar_chave(env, chave1, texto):
    """Transaction advisory lock on ``(chave1, hashtext(texto))``.

    Free: taken until the end of the transaction. Held by another transaction (same click
    running in parallel): wait for it to finish, then ``ConcurrencyError`` — the RPC layer
    retries the call in a new transaction, which sees what the first one committed.
    """
    chaves = SQL("%s, hashtext(%s)", chave1, texto)
    if env.execute_query(SQL("SELECT pg_try_advisory_xact_lock(%s)", chaves))[0][0]:
        return
    env.execute_query(SQL("SELECT pg_advisory_xact_lock(%s)", chaves))
    raise _repetido(env)


def obter_lote(env, company, chave, tipo, resumo=None):
    """Return the ``gzc.lote`` of ``(company, chave)``, creating it on first use.

    Same key → same batch (idempotency of ``aplicar_lote``/``desfazer``).
    The second element of the result tells whether the batch already existed.

    Written as superuser with ``user_id`` = the real user (A-2: batches are read-only for
    Operators). Two requests with the same key at the same time (B-3 V27, B-8 V32): the key
    is checked under an advisory lock **before** inserting — the second request waits for the
    first and retries (``ConcurrencyError``), then finds its batch (``existia=True``). The
    unique index stays as the safety net: the insert is ``ON CONFLICT DO NOTHING`` without
    error logging, so even the last-instant race ends in a retry, never in an ERROR line.
    """
    Lote = env['gzc.lote'].sudo()
    _esperar_chave(env, company.id, 'gzc-lote:' + chave)
    lote = Lote.search([('company_id', '=', company.id), ('chave', '=', chave)], limit=1)
    if lote:
        return lote.with_env(env), True
    agora = _fields.Datetime.now()
    try:
        with env.cr.savepoint(flush=False):
            env.cr.execute(SQL(
                """INSERT INTO gzc_lote (company_id, chave, tipo, user_id, resumo_json,
                                         create_uid, create_date, write_uid, write_date)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (company_id, chave) DO NOTHING
                   RETURNING id""",
                company.id, chave, tipo, env.uid, _json.dumps(resumo or {}),
                env.uid, agora, env.uid, agora), log_exceptions=False)
            linha = env.cr.fetchone()
    except (_pg_errors.SerializationFailure, _pg_errors.UniqueViolation):
        raise _repetido(env) from None
    if not linha:
        raise _repetido(env)
    return Lote.browse(linha[0]).with_env(env), False


def marcar_revisado(env, decisoes):
    """Manager review of ``decisoes`` (the caller checked the role and the companies).

    The review fields are the only ones a decision accepts after creation; they are written
    here, as superuser, with the real user — never directly by the client (A-2).
    """
    pendentes = decisoes.filtered(lambda d: not d.revisado_em)
    pendentes.sudo().write({'revisado_por_id': env.uid, 'revisado_em': _fields.Datetime.now()})
    return pendentes


# =============================================================================
# Metrics and circuit breaker (T13 — decisao_admin §2.4 ``metricas``, §2.8 item 3, §6 item 1)
# =============================================================================
#
# Definitions (one source: ``gzc.decisao``; the ``desfeita`` records and the ``legado``
# channel are outside every ratio — they are not decisions of this engine):
#
# * effective decision: ``resultado`` in aceitou/ajustou/manual/rejeitou;
# * undone: an effective decision referenced by a ``desfeita`` record (``decisao_desfeita_id``),
#   whenever the undo happened;
# * ``precisao_verde`` = effective decisions whose suggestion was green (``faixa='verde'``) with
#   ``resultado='aceitou'`` and not undone ÷ effective decisions whose suggestion was green;
# * ``precisao_confira`` = idem for suggestions shown as Check (``exibicao='confira'``);
# * ``um_clique`` = ``aceitou`` (accepted without editing) ÷ all effective decisions;
# * ``automatico.pct`` = effective decisions of channel ``auto`` ÷ all effective decisions;
#   ``automatico.desfeitas`` = how many of those were undone;
# * ``pendencias_idade``: age in days (reference date − line date) of the statement lines not
#   reconciled yet: median (``p50``) and how many are older than 30 days (``mais_30d``).
#
# Ratios are percentages with one decimal, or ``None`` when the denominator is zero.

# Imports of the T13 section kept here so the T6 part above stays untouched.
import logging as _logging  # noqa: E402
from datetime import timedelta as _timedelta  # noqa: E402
from statistics import median as _median  # noqa: E402

from odoo import fields as _fields  # noqa: E402

_logger = _logging.getLogger(__name__)

#: Results that count as a decision of the engine (everything but the undo records).
RESULTADOS_EFETIVOS = ('aceitou', 'ajustou', 'manual', 'rejeitou')
#: Channels outside the metrics (decisions copied from the old suite).
CANAIS_FORA_DAS_METRICAS = ('legado',)
#: Window of the circuit breaker (decisao_admin §2.2 ``gzc_precisao_min``).
DIAS_DISJUNTOR = 30
DIAS_PENDENCIA = 30


def _pct(numerador, denominador):
    return round(100.0 * numerador / denominador, 1) if denominador else None


def _empresas(env, companies):
    if isinstance(companies, (list, tuple, set)):
        return env['res.company'].browse(sorted({int(c) for c in companies}))
    return companies


def _intervalo(periodo):
    """``{de, ate}`` (dates or ISO strings; ``ate`` default today, ``de`` default 30 days
    before) → (start datetime, end datetime exclusive, end date)."""
    periodo = periodo or {}
    ate = _fields.Date.to_date(periodo.get('ate')) or _fields.Date.today()
    de = _fields.Date.to_date(periodo.get('de')) or ate - _timedelta(days=DIAS_DISJUNTOR)
    return (_fields.Datetime.to_datetime(de),
            _fields.Datetime.to_datetime(ate + _timedelta(days=1)), ate)


def _efetivas(env, dominio):
    """Effective decisions of ``dominio`` and the set of ids that were undone."""
    Decisao = env['gzc.decisao']
    decisoes = Decisao.search_fetch(
        dominio + [('resultado', 'in', RESULTADOS_EFETIVOS),
                   ('canal', 'not in', CANAIS_FORA_DAS_METRICAS)],
        ['faixa', 'exibicao', 'resultado', 'canal'])
    desfeitas = set()
    if decisoes:
        grupos = Decisao._read_group([('resultado', '=', 'desfeita'),
                                      ('decisao_desfeita_id', 'in', decisoes.ids)],
                                     ['decisao_desfeita_id'], ['__count'])
        desfeitas = {original.id for original, _n in grupos}
    return decisoes, desfeitas


def _precisao(decisoes, desfeitas, filtro):
    base = decisoes.filtered(filtro)
    certas = base.filtered(lambda d: d.resultado == 'aceitou' and d.id not in desfeitas)
    return len(certas), len(base)


def metricas(env, companies, periodo):
    """The 4 quality metrics of ``companies`` in ``periodo`` (see definitions above).

    :param companies: ``res.company`` recordset or list of ids (the caller checks access).
    :param dict periodo: ``{de, ate}``; decisions by ``create_date`` inside the period.
    :return: ``{precisao_verde, precisao_confira, um_clique, automatico: {pct, desfeitas},
        pendencias_idade: {p50, mais_30d}, disjuntor: {company_id: bool}, contagens: {...}}``.
    """
    companies = _empresas(env, companies)
    inicio, fim, ate = _intervalo(periodo)
    decisoes, desfeitas = _efetivas(env, [('company_id', 'in', companies.ids),
                                          ('create_date', '>=', inicio),
                                          ('create_date', '<', fim)])
    verde_ok, verde_n = _precisao(decisoes, desfeitas, lambda d: d.faixa == 'verde')
    confira_ok, confira_n = _precisao(decisoes, desfeitas, lambda d: d.exibicao == 'confira')
    total = len(decisoes)
    aceitas = len(decisoes.filtered(lambda d: d.resultado == 'aceitou'))
    auto = decisoes.filtered(lambda d: d.canal == 'auto')
    auto_desfeitas = len([d for d in auto if d.id in desfeitas])

    referencia = min(ate, _fields.Date.today())
    linhas = env['account.bank.statement.line'].search_fetch(
        [('company_id', 'in', companies.ids), ('gzc_estado', '!=', 'conciliada'),
         ('amount', '!=', 0), ('date', '<=', referencia)], ['date'])
    idades = [(referencia - linha.date).days for linha in linhas]
    return {
        'precisao_verde': _pct(verde_ok, verde_n),
        'precisao_confira': _pct(confira_ok, confira_n),
        'um_clique': _pct(aceitas, total),
        'automatico': {'pct': _pct(len(auto), total), 'desfeitas': auto_desfeitas},
        'pendencias_idade': {'p50': _median(idades) if idades else None,
                             'mais_30d': sum(1 for i in idades if i > DIAS_PENDENCIA)},
        'disjuntor': {company.id: bool(company.gzc_disjuntor_ativo) for company in companies},
        'contagens': {'decisoes': total, 'verde': verde_n, 'verde_certas': verde_ok,
                      'confira': confira_n, 'confira_certas': confira_ok, 'aceitas': aceitas,
                      'automaticas': len(auto), 'pendencias': len(idades)},
    }


def precisao_verde_recente(company, dias=DIAS_DISJUNTOR):
    """``(certas, total)`` of the green suggestions decided in ``company`` in the last ``dias``."""
    company.ensure_one()
    desde = _fields.Datetime.now() - _timedelta(days=dias)
    decisoes, desfeitas = _efetivas(company.env, [('company_id', '=', company.id),
                                                  ('create_date', '>=', desde)])
    return _precisao(decisoes, desfeitas, lambda d: d.faixa == 'verde')


def disjuntor_ativo(company):
    """Should the circuit breaker of ``company`` be tripped now? (decisao_admin §2.2/§2.8.3)

    Tripped when, in the last 30 days, there are at least ``gzc_disjuntor_min`` decisions on
    green suggestions and their precision is below ``gzc_precisao_min``. Computed live; the
    stored ``res.company.gzc_disjuntor_ativo`` is what the rest of the module reads, written by
    the daily job :func:`atualizar_disjuntores`.
    """
    certas, total = precisao_verde_recente(company)
    if not total or total < company.gzc_disjuntor_min:
        return False
    return 100.0 * certas / total < company.gzc_precisao_min


def atualizar_disjuntores(env, companies=None):
    """Daily job ``gzc_disjuntor_diario``: store the breaker state of every company.

    When the state of a company changes, the suggestions whose display depends on it
    (``pronto`` when tripping, green ``confira`` when resetting) are dropped and the suggestion
    job is triggered to recompute them, so the screen never shows a stale Ready.
    Runs as the cron user (superuser); returns ``{company_id: bool}``.
    """
    Company = env['res.company']
    companies = _empresas(env, companies) if companies is not None else Company.search([])
    estados, mudaram = {}, Company
    for company in companies:
        ativo = disjuntor_ativo(company)
        estados[company.id] = ativo
        if bool(company.gzc_disjuntor_ativo) != ativo:
            company.write({'gzc_disjuntor_ativo': ativo})
            mudaram |= company
            _logger.info("gzc disjuntor: company %s %s", company.id, 'tripped' if ativo else 'reset')
    if mudaram:
        Sugestao = env['gzc.sugestao']
        afetadas = Sugestao.search([('company_id', 'in', mudaram.filtered('gzc_disjuntor_ativo').ids),
                                    ('exibicao', '=', 'pronto')])
        afetadas |= Sugestao.search([
            ('company_id', 'in', (mudaram - mudaram.filtered('gzc_disjuntor_ativo')).ids),
            ('faixa_motor', '=', 'verde'), ('exibicao', '=', 'confira')])
        afetadas.unlink()
        cron = env.ref('gz_conciliacao.gzc_cron_sugerir_pendentes', raise_if_not_found=False)
        if cron:
            cron._trigger()
    return estados
