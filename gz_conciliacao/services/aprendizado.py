# -*- coding: utf-8 -*-
"""Learning from reconciliation decisions (decisao_admin §3.8, task T8).

Single owner of the writes on ``gzc.padrao`` / ``gzc.padrao.evento``
(validacoes_admin V8 item 8): every write here runs with ``sudo()`` **and**
with the company taken from the statement line, never from the user
(defect D-4). Operators only read those models through the ACL.

Public API
==========

* :func:`registrar` ``(env, decisao, tipo)``: called by the applier (T6)
  after ``aplicar`` (``tipo='aplicou'``) and ``desfazer`` (``tipo='desfez'``).
* :func:`reconstruir` ``(env, company, meses=12) -> dict``: idempotent upsert
  of ``origem='historico'`` events from the reconciled lines of the period.
* :func:`recalcular_estatistica` ``(env, padroes)``: materializes ``n_pos``,
  ``n_neg``, ``predominancia``... from the events (never increments).
* :func:`esquecer` ``(env, padrao, chave)``: ``estado='revogado'`` + negative.
* :func:`consultar` ``(env, company) -> list[PadraoInfo]``: active patterns
  converted to the engine type, for ``services/contexto.py`` (T9).
* :func:`agendar_reconstrucao` ``(env, companies)``: marks companies for the
  ``gzc_reconstruir_aprendizado`` cron and triggers it.

What is learned (always from the real move, re-read with ``_seek_for_lines``)
============================================================================

* ``classificacao``: the counterpart with the **largest** amount (a split
  teaches only its main account). If that counterpart is in an excluded
  account (receivable, payable, cash, credit card, the journal suspense,
  the company ``transfer_account_id`` or an intercompany account of
  ``gzc.par.empresa``) nothing is learned: matching a título with a small
  write-off never teaches the write-off account (defect D-5).
* ``parceiro``: the line was matched against a título of partner P and its
  text has a ``documento`` or ``texto`` key → pattern key → P.
* Generic key (``chave_padrao`` → ``None``) → nothing.

How the engine uses the statistics (implemented by the engine, T5)
=================================================================

* L7 (classification, blue): ``estado='ativo'`` and ``n_pos >= 3`` and
  ``predominancia >= 0.8`` and (no negative or last negative more than
  60 days ago).
* L4 (partner): green only with ``n_pos >= 3`` and ``n_neg == 0`` and
  ``predominancia == 1.0``; otherwise blue.
* Revoked patterns are ignored (:func:`consultar` does not return them).
"""
import datetime
import json
import logging
from collections import defaultdict
from statistics import median

from odoo import fields
from odoo.tools import html2plaintext

from ..motor import normalizar as norm
from ..motor.tipos import PadraoInfo
from . import contas as svc_contas

_logger = logging.getLogger(__name__)

TIPOS_REGISTRO = ('aplicou', 'desfez')

#: Engine thresholds (documentation of the contract with T5, decisao §3.8).
L7_MIN_POS = 3
L7_MIN_PREDOMINANCIA = 0.8
L7_DIAS_SEM_NEGATIVO = 60
L4_VERDE_MIN_POS = 3

#: Account types that never become a classification destination.
TIPOS_CONTA_EXCLUIDOS = frozenset({
    'asset_receivable', 'liability_payable', 'asset_cash', 'liability_credit_card',
})
TIPOS_CONTA_TITULO = frozenset({'asset_receivable', 'liability_payable'})

PARAM_RECONSTRUIDO = 'gz_conciliacao.reconstruido.%d'
PARAM_PENDENTES = 'gz_conciliacao.reconstruir_pendentes'
LOTE_LINHAS = 200


# ---------------------------------------------------------------------------
# Line → key
# ---------------------------------------------------------------------------

class _LinhaChave:
    """Minimal object accepted by :func:`motor.normalizar.chave_padrao`."""
    __slots__ = ('texto', 'texto_bruto', 'partner_id')

    def __init__(self, texto, texto_bruto, partner_id):
        self.texto = texto
        self.texto_bruto = texto_bruto
        self.partner_id = partner_id


def texto_bruto_da_linha(st_line):
    """``texto_bruto`` of a statement line as the engine sees it:
    ``transaction_details`` values + plain-text ``narration``."""
    narracao = html2plaintext(st_line.narration) if st_line.narration else ''
    return norm.juntar_textos(st_line.transaction_details, narracao)


def _documentos_proprios(company):
    return tuple(d for d in (company.vat, company.partner_id.vat) if d)


def _chave_sem_parceiro(st_line):
    """``(tipo_chave, chave)`` from the text only (``documento`` → ``texto``) or None."""
    proxy = _LinhaChave(st_line.payment_ref or '', texto_bruto_da_linha(st_line), None)
    return norm.chave_padrao(proxy, _documentos_proprios(st_line.company_id))


def chaves_classificacao(st_line):
    """Keys under which a classification is learned for ``st_line``.

    The engine computes ``chave_padrao`` on the *pending* line (document →
    partner already on the line → text). After the applier writes the
    partner on the liquidity line, the core copies it to the statement line,
    so the pending-time partner is unknown here. To stay consistent with the
    engine in both cases we learn under the document key when there is one
    (the engine also picks it first), otherwise under the text key **and**,
    when the line has a partner, under ``partner:<id>``.
    """
    base = _chave_sem_parceiro(st_line)
    if base and base[0] == norm.TIPO_CHAVE_DOCUMENTO:
        return [base]
    chaves = [base] if base else []
    if st_line.partner_id:
        chaves.append((norm.TIPO_CHAVE_PARCEIRO, 'partner:%d' % st_line.partner_id.id))
    return chaves


def _sentido(st_line):
    return 'entrada' if st_line.amount > 0 else 'saida'


# ---------------------------------------------------------------------------
# Real move → what to learn
# ---------------------------------------------------------------------------

def _contas_excluidas(env, company):
    """Accounts that never teach a classification in ``company``: the technical accounts
    (bank suspense, outstanding receipts/payments, internal transfer, intercompany current
    accounts — :func:`contas.contas_tecnicas`). A statement line matched against a payment
    posts to the outstanding account; learning it would later suggest "Post to Outstanding
    Payments" as a category."""
    empresa = company.sudo()
    return svc_contas.contas_tecnicas(empresa.env, empresa)


def _titulos_casados(contrapartida):
    """Items of other moves reconciled with ``contrapartida``."""
    outros = (contrapartida.matched_debit_ids.debit_move_id
              | contrapartida.matched_credit_ids.credit_move_id)
    return outros.filtered(lambda aml: aml.move_id != contrapartida.move_id)


def _o_que_aprender(st_line, contas_excluidas):
    """List of pattern keys taught by the reconciled move of ``st_line``.

    Each item: ``dict(sentido, tipo, tipo_chave, chave, destino_account_id,
    destino_partner_id, destino_product_id, destino_analytic)``.
    """
    _liquidez, suspensa, outras = st_line._seek_for_lines()
    outras = outras.filtered(lambda aml: not aml.tax_line_id and not aml.display_type == 'tax')
    if not outras:
        return []
    sentido = _sentido(st_line)
    itens = []

    # classificacao: the largest counterpart only (split → main account).
    maior = max(outras, key=lambda aml: (abs(aml.balance), -aml.id))
    conta = maior.account_id
    excluida = (conta.account_type in TIPOS_CONTA_EXCLUIDOS
                or conta == st_line.journal_id.suspense_account_id
                or conta == st_line.journal_id.default_account_id
                or conta in contas_excluidas)
    if not excluida:
        for tipo_chave, chave in chaves_classificacao(st_line):
            itens.append({
                'sentido': sentido, 'tipo': 'classificacao',
                'tipo_chave': tipo_chave, 'chave': chave,
                'destino_account_id': conta.id,
                'destino_partner_id': maior.partner_id.id or False,
                'destino_product_id': maior.product_id.id or False,
                'destino_analytic': maior.analytic_distribution or False,
            })

    # parceiro: matched a título of partner P and the text has a key.
    titulos = outras.filtered(lambda aml: aml.account_id.account_type in TIPOS_CONTA_TITULO)
    candidatos = []
    for contrapartida in titulos:
        for titulo in _titulos_casados(contrapartida):
            parceiro = titulo.partner_id or contrapartida.partner_id
            if parceiro:
                candidatos.append((abs(contrapartida.balance), -parceiro.id, parceiro))
    if candidatos:
        chave = _chave_sem_parceiro(st_line)
        if chave:
            parceiro = max(candidatos, key=lambda c: (c[0], c[1]))[2]
            itens.append({
                'sentido': sentido, 'tipo': 'parceiro',
                'tipo_chave': chave[0], 'chave': chave[1],
                'destino_account_id': False,
                'destino_partner_id': parceiro.id,
                'destino_product_id': False,
                'destino_analytic': False,
            })
    return itens


def _chave_unica(company_id, item):
    return (company_id, item['sentido'], item['tipo'], item['chave'],
            item['destino_account_id'] or 0, item['destino_partner_id'] or 0)


def _modelos(env, company):
    """Pattern/event models with sudo, pinned to the line's company (V8)."""
    ctx = {'allowed_company_ids': [company.id], 'active_test': False}
    return (env['gzc.padrao'].sudo().with_company(company).with_context(**ctx),
            env['gzc.padrao.evento'].sudo().with_company(company).with_context(**ctx))


def _padrao_upsert(Padrao, company, item, cache=None):
    chave = _chave_unica(company.id, item)
    if cache is not None and chave in cache:
        return cache[chave]
    dominio = [
        ('company_id', '=', company.id), ('sentido', '=', item['sentido']),
        ('tipo', '=', item['tipo']), ('chave', '=', item['chave']),
        ('destino_account_id', '=', item['destino_account_id'] or False),
        ('destino_partner_id', '=', item['destino_partner_id'] or False),
    ]
    padrao = Padrao.search(dominio, limit=1)
    if not padrao:
        padrao = Padrao.create({**item, 'company_id': company.id})
    if cache is not None:
        cache[chave] = padrao
    return padrao


def _evento_upsert(Evento, padrao, st_line, tipo, origem, decisao=None):
    """Create the event unless (line, pattern, type) already exists. Returns True if created."""
    existe = Evento.search_count([
        ('statement_line_id', '=', st_line.id), ('padrao_id', '=', padrao.id), ('tipo', '=', tipo),
    ], limit=1)
    if existe:
        return False
    Evento.create({
        'padrao_id': padrao.id, 'statement_line_id': st_line.id, 'tipo': tipo,
        'origem': origem, 'decisao_id': decisao.id if decisao else False,
    })
    return True


# ---------------------------------------------------------------------------
# registrar
# ---------------------------------------------------------------------------

def registrar(env, decisao, tipo):
    """Learn from a decision just applied (``'aplicou'``) or undone (``'desfez'``).

    ``decisao`` is the ``gzc.decisao`` just recorded (for ``'desfez'``, the
    undo decision or the original one: only its statement line is used).
    Returns ``{'positivos': n, 'negativos': n, 'padrao_ids': [...]}``.
    """
    if tipo not in TIPOS_REGISTRO:
        raise ValueError("aprendizado.registrar: unknown tipo %r" % (tipo,))
    resultado = {'positivos': 0, 'negativos': 0, 'padrao_ids': []}
    decisao = decisao.sudo()
    st_line = decisao.statement_line_id
    if not st_line or (tipo == 'aplicou' and decisao.canal == 'legado'):
        return resultado
    company = st_line.company_id
    Padrao, Evento = _modelos(env, company)
    st_line = st_line.sudo().with_company(company)
    tocados = Padrao.browse()

    if tipo == 'aplicou':
        for item in _o_que_aprender(st_line, _contas_excluidas(env, company)):
            padrao = _padrao_upsert(Padrao, company, item)
            if _evento_upsert(Evento, padrao, st_line, 'positivo', 'decisao', decisao):
                resultado['positivos'] += 1
            tocados |= padrao
        sugerido = _padrao_sugerido(Padrao, decisao, company)
        if decisao.resultado == 'ajustou' and sugerido:
            if _evento_upsert(Evento, sugerido, st_line, 'negativo', 'decisao', decisao):
                resultado['negativos'] += 1
            tocados |= sugerido
    else:  # desfez
        positivos = Evento.search([('statement_line_id', '=', st_line.id), ('tipo', '=', 'positivo')])
        afetados = positivos.padrao_id
        positivos.filtered(lambda e: e.origem == 'decisao').unlink()
        for padrao in afetados:
            if _evento_upsert(Evento, padrao, st_line, 'negativo', 'decisao', decisao):
                resultado['negativos'] += 1
        tocados |= afetados

    if tocados:
        recalcular_estatistica(env, tocados)
    resultado['padrao_ids'] = tocados.ids
    _logger.debug("gzc learning: decision %s tipo=%s +%s -%s patterns=%s",
                  decisao.id, tipo, resultado['positivos'], resultado['negativos'], len(tocados))
    return resultado


def _padrao_sugerido(Padrao, decisao, company):
    dados = decisao.sugestao_json or {}
    padrao_id = dados.get('padrao_id') if isinstance(dados, dict) else None
    if not padrao_id:
        return Padrao.browse()
    padrao = Padrao.browse(int(padrao_id)).exists()
    return padrao if padrao.company_id == company else Padrao.browse()


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------

def recalcular_estatistica(env, padroes):
    """Recompute the materialized statistics of ``padroes`` and of their siblings
    (same company, direction, type and key: predominance depends on them).

    ``n_pos``/``n_neg`` = COUNT DISTINCT statement lines; never incremented.
    """
    if not padroes:
        return
    padroes = padroes.sudo().with_context(active_test=False)
    Padrao = padroes.browse()
    for company in padroes.company_id:
        Padrao_c, Evento = _modelos(env, company)
        grupos = {(p.sentido, p.tipo, p.chave) for p in padroes if p.company_id == company}
        todos = Padrao_c.browse()
        for sentido, tipo, chave in sorted(grupos):
            todos |= Padrao_c.search([
                ('company_id', '=', company.id), ('sentido', '=', sentido),
                ('tipo', '=', tipo), ('chave', '=', chave),
            ])
        contagem = defaultdict(int)
        ultimo_neg = {}
        for padrao, tipo_ev, n, ultimo in Evento._read_group(
                [('padrao_id', 'in', todos.ids)], ['padrao_id', 'tipo'],
                ['statement_line_id:count_distinct', 'create_date:max']):
            contagem[(padrao.id, tipo_ev)] = n
            if tipo_ev == 'negativo':
                ultimo_neg[padrao.id] = ultimo
        valores = defaultdict(list)
        datas = defaultdict(list)
        for evento in Evento.search_fetch(
                [('padrao_id', 'in', todos.ids), ('tipo', '=', 'positivo')],
                ['padrao_id', 'statement_line_id']):
            valores[evento.padrao_id.id].append(abs(evento.statement_line_id.amount))
            datas[evento.padrao_id.id].append(evento.statement_line_id.date)

        soma_ativos = defaultdict(int)
        for p in todos:
            if p.estado == 'ativo':
                soma_ativos[(p.sentido, p.tipo, p.chave)] += contagem[(p.id, 'positivo')]
        for p in todos:
            n_pos = contagem[(p.id, 'positivo')]
            soma = soma_ativos[(p.sentido, p.tipo, p.chave)] + (n_pos if p.estado != 'ativo' else 0)
            ultima = max(datas[p.id]) if datas[p.id] else None
            vals = {
                'n_pos': n_pos,
                'n_neg': contagem[(p.id, 'negativo')],
                'predominancia': round(n_pos / soma, 4) if soma else 0.0,
                'ultimo_negativo_em': ultimo_neg.get(p.id) or False,
                'mediana_valor': median(valores[p.id]) if valores[p.id] else 0.0,
                'ultima_vez': datetime.datetime.combine(ultima, datetime.time()) if ultima else False,
            }
            p.write(vals)
        Padrao |= todos
    return Padrao


# ---------------------------------------------------------------------------
# esquecer
# ---------------------------------------------------------------------------

def esquecer(env, padrao, chave=None):
    """Forget a pattern: ``estado='revogado'`` plus a negative event.

    The negative is attached to the most recent line that taught the
    pattern (an event needs a statement line). Idempotent: forgetting a
    revoked pattern changes nothing. ``chave`` is the API idempotency key
    (kept for the caller; the state itself makes the call idempotent).
    """
    padrao = padrao.sudo().with_context(active_test=False)
    padrao.ensure_one()
    if padrao.estado == 'revogado':
        return {'ok': True, 'repetida': True}
    company = padrao.company_id
    Padrao, Evento = _modelos(env, company)
    padrao = Padrao.browse(padrao.id)
    padrao.write({'estado': 'revogado'})
    ultimo = Evento.search([('padrao_id', '=', padrao.id), ('tipo', '=', 'positivo')],
                           order='id desc', limit=1)
    if ultimo:
        _evento_upsert(Evento, padrao, ultimo.statement_line_id, 'negativo', 'decisao')
    recalcular_estatistica(env, padrao)
    return {'ok': True, 'repetida': False}


# ---------------------------------------------------------------------------
# reconstruir
# ---------------------------------------------------------------------------

def reconstruir(env, company, meses=12):
    """Rebuild the learning of ``company`` from its reconciled lines of the last ``meses``.

    Idempotent upsert of ``origem='historico'`` positive events (the unique
    index ``(statement_line_id, padrao_id, tipo)`` guarantees one count per
    line); historical positives of lines that are no longer reconciled are
    removed. Statistics are recomputed and
    ``gz_conciliacao.reconstruido.<company_id>`` stores the date and total.
    No commit here: the cron commits between companies.
    """
    company.ensure_one()
    Padrao, Evento = _modelos(env, company)
    Linha = env['account.bank.statement.line'].sudo().with_company(company).with_context(
        allowed_company_ids=[company.id])
    desde = fields.Date.context_today(Linha) - datetime.timedelta(days=round(meses * 30.4375))
    ids = Linha.search([
        ('company_id', '=', company.id), ('is_reconciled', '=', True), ('date', '>=', desde),
    ], order='date, id').ids

    contas_excluidas = _contas_excluidas(env, company)
    cache = {
        _chave_unica(company.id, {
            'sentido': p.sentido, 'tipo': p.tipo, 'chave': p.chave,
            'destino_account_id': p.destino_account_id.id,
            'destino_partner_id': p.destino_partner_id.id}): p
        for p in Padrao.search([('company_id', '=', company.id)])
    }
    existentes = {
        (e.statement_line_id.id, e.padrao_id.id)
        for e in Evento.search_fetch([('company_id', '=', company.id), ('tipo', '=', 'positivo')],
                                     ['statement_line_id', 'padrao_id'])
    }
    tocados = Padrao.browse()
    novos = 0
    for inicio in range(0, len(ids), LOTE_LINHAS):
        lote = Linha.browse(ids[inicio:inicio + LOTE_LINHAS])
        criar = []
        for st_line in lote:
            for item in _o_que_aprender(st_line, contas_excluidas):
                padrao = _padrao_upsert(Padrao, company, item, cache)
                tocados |= padrao
                if (st_line.id, padrao.id) in existentes:
                    continue
                existentes.add((st_line.id, padrao.id))
                criar.append({'padrao_id': padrao.id, 'statement_line_id': st_line.id,
                              'tipo': 'positivo', 'origem': 'historico'})
        if criar:
            Evento.create(criar)
            novos += len(criar)
        env.invalidate_all()  # keep memory flat over large periods

    orfaos = Evento.search([
        ('company_id', '=', company.id), ('tipo', '=', 'positivo'), ('origem', '=', 'historico'),
        ('statement_line_id.is_reconciled', '=', False),
    ])
    removidos = len(orfaos)
    tocados |= orfaos.padrao_id
    orfaos.unlink()

    if tocados:
        recalcular_estatistica(env, tocados)
    total = len({e.statement_line_id.id for e in Evento.search_fetch(
        [('company_id', '=', company.id), ('tipo', '=', 'positivo')], ['statement_line_id'])})
    env['ir.config_parameter'].sudo().set_param(
        PARAM_RECONSTRUIDO % company.id,
        json.dumps({'data': fields.Datetime.to_string(fields.Datetime.now()), 'total': total}))
    resumo = {'company_id': company.id, 'linhas': len(ids), 'eventos_novos': novos,
              'eventos_removidos': removidos, 'padroes': len(tocados), 'total': total}
    _logger.info("gzc learning rebuilt: company=%s lines=%s new=%s removed=%s patterns=%s",
                 company.id, len(ids), novos, removidos, len(tocados))
    return resumo


def agendar_reconstrucao(env, companies):
    """Queue ``companies`` for the rebuild cron and trigger it."""
    ICP = env['ir.config_parameter'].sudo()
    pendentes = _ler_pendentes(ICP) | set(companies.ids)
    ICP.set_param(PARAM_PENDENTES, ','.join(str(i) for i in sorted(pendentes)))
    cron = env.ref('gz_conciliacao.ir_cron_gzc_reconstruir_aprendizado', raise_if_not_found=False)
    if cron:
        cron.sudo()._trigger()


def _ler_pendentes(ICP):
    valor = ICP.get_param(PARAM_PENDENTES) or ''
    return {int(v) for v in valor.split(',') if v.strip().isdigit()}


def empresas_pendentes(env):
    """Companies queued explicitly, plus companies never rebuilt."""
    ICP = env['ir.config_parameter'].sudo()
    pendentes = _ler_pendentes(ICP)
    todas = env['res.company'].sudo().search([])
    for company in todas:
        if not ICP.get_param(PARAM_RECONSTRUIDO % company.id):
            pendentes.add(company.id)
    return todas.filtered(lambda c: c.id in pendentes)


def cron_reconstruir(env):
    """Cron body: one company per commit, stops when the cron time is over."""
    ICP = env['ir.config_parameter'].sudo()
    commit_progress = env['ir.cron']._commit_progress
    empresas = empresas_pendentes(env)
    commit_progress(remaining=len(empresas))
    for company in empresas:
        reconstruir(env, company)
        restantes = _ler_pendentes(ICP) - {company.id}
        ICP.set_param(PARAM_PENDENTES, ','.join(str(i) for i in sorted(restantes)))
        if not commit_progress(1):
            break


# ---------------------------------------------------------------------------
# consultar
# ---------------------------------------------------------------------------

def _para_data(valor):
    if not valor:
        return None
    return valor.date() if isinstance(valor, datetime.datetime) else valor


def consultar(env, company):
    """Active patterns of ``company`` as :class:`motor.tipos.PadraoInfo` (for T9).

    Read without sudo: the record rules apply (the caller works with
    ``with_company(company)``). Money in cents; dates as ``datetime.date``.
    """
    campos = ['company_id', 'sentido', 'tipo', 'tipo_chave', 'chave', 'destino_account_id',
              'destino_partner_id', 'destino_product_id', 'estado', 'n_pos', 'n_neg',
              'predominancia', 'ultimo_negativo_em', 'mediana_valor', 'ultima_vez']
    padroes = env['gzc.padrao'].search_fetch(
        [('company_id', '=', company.id), ('estado', '=', 'ativo')], campos, order='id')
    return [PadraoInfo(
        id=p.id,
        company_id=p.company_id.id,
        sentido=p.sentido,
        tipo=p.tipo,
        tipo_chave=p.tipo_chave,
        chave=p.chave,
        destino_account_id=p.destino_account_id.id or None,
        destino_partner_id=p.destino_partner_id.id or None,
        destino_product_id=p.destino_product_id.id or None,
        estado=p.estado,
        n_pos=p.n_pos,
        n_neg=p.n_neg,
        predominancia=float(p.predominancia),
        ultimo_negativo_em=_para_data(p.ultimo_negativo_em),
        mediana_valor=int(round(p.mediana_valor * 100)) if p.mediana_valor else None,
        ultima_vez=_para_data(p.ultima_vez),
    ) for p in padroes]
