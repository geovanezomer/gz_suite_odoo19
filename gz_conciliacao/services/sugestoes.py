# -*- coding: utf-8 -*-
"""Suggestion orchestrator (decisao_admin §2.3, §2.8 item 1, §3.5).

``snapshot`` + ``candidatos`` + ``contexto`` -> ``motor.sugerir(...)`` (V10)
-> ``gzc.sugestao`` written in batch (one record per statement line: the old
ones of the recalculated lines are removed and the new ones created in one
``create``).

The engine is called **once per company** with only that company's
candidates, so a line of company A can never receive an item of company C
(defect D-6), whatever ``env.companies`` or superuser mode say.  As a second
guard, reserved items outside the company's candidate set are dropped before
writing (and ``gzc.sugestao.aml_ids`` is ``check_company``).

Fingerprint (``impressao``, §3.5): SHA-1 of the line id, amount, the reserved
items with their residuals, the rule's ``write_date``, the engine version, the
policy hash and (engine 2.0.1, audit A-1) the proposal itself: action, band,
display level, rule and target.  :func:`impressao_vigente` recomputes it from
the database so the applier/API can refuse a stale **or edited** suggestion.

Writes (audit A-1, V25): Operators only read ``gzc.sugestao``. The candidates,
rules and patterns are read with the caller's rights (never ``sudo``: defect
D-6); only the final replacement of the rows — whose values come from the
engine, ``company_id`` being related to the statement line — runs as
superuser, in :func:`_gravar`.  The cron model at the bottom only hosts the
scheduled job ``gz_conciliacao.gzc_cron_sugerir_pendentes``.
"""
import logging
import time

from odoo import Command, api, fields, models
from odoo.fields import Domain

from .. import motor as pacote_motor
from ..motor import alocacao, camadas, confianca, tipos
from . import candidatos as svc_candidatos
from . import contexto as svc_contexto
from . import snapshot
from .snapshot import centavos

_logger = logging.getLogger(__name__)

#: Batch size of the scheduled job (decisao_admin §2.8).
LOTE_CRON = 200

BLOQUEIO_LOTE_GRANDE = "large batch: too many open items in the window, use filters"


def dominio_pendentes(env, journal=None):
    """Pending (``gzc_estado = pendente``), non-zero lines of a journal or of ``env.companies``."""
    dominio = [('gzc_estado', '=', 'pendente'), ('amount', '!=', 0)]
    if journal:
        return dominio + [('journal_id', '=', journal.id)]
    return dominio + [('company_id', 'in', env.companies.ids)]


# ---------------------------------------------------------------- fingerprint
def impressao(linha_id, valor, amls, regra_write_date, versao_motor, config_hash, proposta=None):
    """SHA-1 fingerprint of a suggestion (§3.5), computed by the engine's own
    ``motor.camadas.impressao`` (single definition for engine, service and applier).

    :param valor: line amount in cents.
    :param amls: iterable of ``(aml_id, residual_in_cents)`` of the reserved items.
    :param regra_write_date: ``write_date`` (string) of the rule used, or ``''``.
    :param config_hash: :func:`.contexto.hash_config` of the company policy.
    :param proposta: :func:`proposta` of the suggestion (action, band, display, rule, target).
    """
    return camadas.impressao(linha_id, valor, amls, regra_write_date or '', config_hash or '',
                             versao_motor or '', proposta=proposta)


def proposta(acao, faixa, exibicao, regra_id, dados):
    """Canonical proposal of a suggestion from its stored values (``dados`` = the JSON of
    ``gzc.sugestao.dados``: only ``alvo`` and ``diferenca`` are read)."""
    dados = dados or {}
    return camadas.proposta_canonica(acao, faixa, exibicao, regra_id, dados.get('alvo'),
                                     dados.get('diferenca'))


def impressao_vigente(env, sugestao):
    """Recompute the fingerprint of a stored ``gzc.sugestao`` from the current data.

    Equal to ``sugestao.impressao`` while the line amount, the residuals of the
    reserved items, the rule and the company policy did not change.
    """
    sugestao.ensure_one()
    linha = sugestao.statement_line_id
    config = svc_contexto.config_empresa(linha.company_id, com_historico=False)
    regra = sugestao.regra_id
    return impressao(
        linha.id, centavos(linha.amount),
        [(aml.id, centavos(aml.amount_residual)) for aml in sugestao.aml_ids],
        fields.Datetime.to_string(regra.write_date) if regra else '',
        sugestao.versao_motor, svc_contexto.hash_config(config),
        proposta=proposta(sugestao.acao, sugestao.faixa_motor, sugestao.exibicao, regra.id,
                          sugestao.dados))


# ------------------------------------------------------------ reservations
def chave_k(sugestao, linha, por_aml):
    """Strength key of a stored proposal (§3.5), in the engine's own format:
    ``motor.alocacao.chave(layer, identification strength, |Δdays|, date, line id)``.

    Smaller is stronger; stored in ``dados['chave_k']`` (JSON list) and sent
    back to the engine as the ``chave_k`` of the external reservations.
    """
    deltas = [abs((linha.data - (c.vencimento or c.data)).days)
              for c in (por_aml.get(a) for a in (sugestao.alvo.aml_ids if sugestao.alvo else ()))
              if c is not None]
    return alocacao.chave(sugestao.camada, confianca.forca_identificacao(sugestao.evidencias),
                          max(deltas, default=0), linha.data, linha.id)


def reservas_vigentes(env, company_id, ids_lote, aml_validos):
    """Reservations of the current suggestions of the **other** pending lines.

    :returns: sorted tuple of ``(aml_id, linha_id, chave_k)`` — or
        ``(aml_id, linha_id, chave_k, consumo)`` for a partial proposal —
        restricted to ``aml_validos`` (the company's current candidates).
    """
    vigentes = env['gzc.sugestao'].search_fetch([
        ('company_id', '=', company_id),
        ('statement_line_id', 'not in', list(ids_lote)),
        ('statement_line_id.is_reconciled', '=', False),
        ('aml_ids', '!=', False),
    ], ['statement_line_id', 'aml_ids', 'dados'], order='id')
    reservas = []
    for sug in vigentes:
        dados = sug.dados or {}
        k = tuple(dados.get('chave_k') or ())
        # Partial proposals carry the cents used per item (``alvo.valores``):
        # sent as the 4th element so the engine can share the item (§3.5-2).
        usados = ((dados.get('alvo') or {}).get('valores') or {})
        for aml_id in sug.aml_ids.ids:
            if aml_id in aml_validos:
                consumo = usados.get(str(aml_id))
                reservas.append((aml_id, sug.statement_line_id.id, k) if consumo is None
                                else (aml_id, sug.statement_line_id.id, k, abs(int(consumo))))
    return tuple(sorted(reservas))


# -------------------------------------------------------------- orchestration
def _motor_real():
    """The engine entry point: ``sugerir_detalhado`` (also returns the external
    lines whose reservation was beaten), else ``sugerir`` (V10)."""
    return getattr(pacote_motor, 'sugerir_detalhado', None) or pacote_motor.sugerir


def _executar(motor, *args, **kwargs):
    """Run ``motor``; accepts both ``sugerir`` (list) and ``sugerir_detalhado``
    (``(list, external_line_ids)``) shapes."""
    saida = motor(*args, **kwargs)
    if isinstance(saida, tuple) and len(saida) == 2 and not isinstance(saida[0], tipos.Sugestao):
        return list(saida[0]), tuple(saida[1])
    return list(saida), ()


def _placeholder(linha, bloqueios=()):
    """'No suggestion' record for a pending line the engine left without output."""
    return tipos.Sugestao(linha_id=linha.id, acao=tipos.ACAO_NENHUMA, faixa=tipos.FAIXA_NENHUMA,
                          exibicao=tipos.EXIBICAO_SEM, camada=tipos.CAMADA_L0,
                          valor=linha.valor, bloqueios=tuple(bloqueios))


def _precisa_registro(linha, hoje):
    """Lines the engine skips on purpose keep no suggestion (reconciled, postponed)."""
    return not linha.conciliada and not (linha.adiada_ate and linha.adiada_ate > hoje)


def _vals(sug, linha, cands, regras_wd, cfg_hash, agora):
    por_aml = cands.por_aml
    aml_ids = [a for a in (sug.alvo.aml_ids if sug.alvo else ()) if a in por_aml]
    descartados = len(sug.alvo.aml_ids) - len(aml_ids) if sug.alvo else 0
    if descartados:
        # Should never happen: the engine only sees this company's candidates.
        _logger.warning("gzc suggestions: line %s, %s reserved item(s) outside the company "
                        "candidates dropped", linha.id, descartados)
    regra_wd = regras_wd.get(sug.regra_id, '') if sug.regra_id else ''
    dados = sug.to_dict()
    marca = impressao(linha.id, linha.valor, [(a, por_aml[a].residual) for a in aml_ids],
                      regra_wd, sug.versao_motor, cfg_hash,
                      proposta=proposta(sug.acao, sug.faixa, sug.exibicao, sug.regra_id, dados))
    dados['impressao'] = marca
    dados['chave_k'] = list(chave_k(sug, linha, por_aml))
    dados['config_hash'] = cfg_hash
    return {
        'statement_line_id': linha.id,
        'acao': sug.acao,
        'faixa_motor': sug.faixa,
        'pronto': sug.pronto,
        'exibicao': sug.exibicao,
        'camada': sug.camada,
        'aml_ids': [Command.set(aml_ids)],
        'dados': dados,
        'regra_id': sug.regra_id or False,
        'padrao_id': sug.padrao_id or False,
        'impressao': marca,
        'versao_motor': sug.versao_motor,
        'calculada_em': agora,
    }


class _Cands:
    """Candidates of one company plus an id lookup."""
    __slots__ = ('dados', 'por_aml')

    def __init__(self, dados):
        self.dados = dados
        self.por_aml = {c.aml_id: c for c in dados.candidatos}


def _recalcular(env, dominio, motor=None, _externas=True):
    """Recompute and store the suggestions of the lines of ``dominio``.

    :param motor: callable with the ``motor.sugerir`` signature (V10); tests
        inject a fake one. Defaults to the real engine.
    :returns: summary dict (counts and the companies skipped as "large batch").
    """
    inicio = time.monotonic()
    motor = motor or _motor_real()
    registros, linhas = snapshot.carregar(env, dominio)
    resumo = {'linhas': len(linhas), 'sugestoes': 0, 'removidas': 0,
              'empresas_lote_grande': [], 'externas_recalculadas': []}
    if not linhas:
        return resumo
    Company = env['res.company']
    por_empresa = {}
    for linha in linhas:
        por_empresa.setdefault(linha.company_id, []).append(linha)
    configs = {cid: svc_contexto.config_empresa(Company.browse(cid)) for cid in sorted(por_empresa)}
    todos_candidatos = svc_candidatos.carregar(registros, linhas, configs)

    agora = fields.Datetime.now()
    vals_list = []
    externas = set()
    for cid in sorted(por_empresa):
        doc = tuple(por_empresa[cid])
        config = configs[cid]
        cands = _Cands(todos_candidatos[cid])
        cfg_hash = svc_contexto.hash_config(config)
        if cands.dados.excedeu:
            resumo['empresas_lote_grande'].append(cid)
            sugestoes, regras_wd = [], {}
            saida = {linha.id: _placeholder(linha, (BLOQUEIO_LOTE_GRANDE,)) for linha in doc}
        else:
            ctx = svc_contexto.carregar(env, Company.browse(cid), doc, config)
            regras_wd = {r.id: r.write_date for r in ctx.regras}
            ids_lote = {linha.id for linha in doc}
            reservas = reservas_vigentes(env, cid, ids_lote, cands.por_aml)
            sugestoes, vencidas = _executar(
                motor, doc, cands.dados.candidatos, ctx.regras, ctx.padroes, ctx.pares, config,
                linhas_contraparte=ctx.linhas_contraparte, reservas=reservas)
            externas.update(vencidas)
            saida = {}
            for sug in sugestoes:
                if sug.linha_id in ids_lote and sug.linha_id not in saida:
                    saida[sug.linha_id] = sug
        for linha in doc:
            sug = saida.get(linha.id)
            if sug is None:
                if not _precisa_registro(linha, config.hoje):
                    continue
                sug = _placeholder(linha)
            vals_list.append(_vals(sug, linha, cands, regras_wd, cfg_hash, agora))

    resumo['removidas'] = _gravar(env, registros, vals_list)
    resumo['sugestoes'] = len(vals_list)
    _logger.info("gzc suggestions: %s lines, %s suggestions, %s companies, %.0f ms, engine %s",
                 resumo['linhas'], resumo['sugestoes'], len(por_empresa),
                 (time.monotonic() - inicio) * 1000, pacote_motor.VERSAO_MOTOR)
    # Lines outside the batch whose reservation this batch beat (§3.5): recomputed
    # once, now seeing the batch's new reservations (no further cascade).
    externas -= set(registros.ids)
    resumo['externas_recalculadas'] = sorted(externas)
    if externas and _externas:
        _recalcular(env, [('id', 'in', sorted(externas)), ('gzc_estado', '=', 'pendente')],
                    motor=motor, _externas=False)
    return resumo


def _gravar(env, registros, vals_list):
    """Replace the suggestions of ``registros`` by ``vals_list``; returns how many were removed.

    The only write of ``gzc.sugestao`` outside the module's own install hooks (audit A-1):
    Operators read the rows but cannot create, change or delete them, so a suggestion can
    never be forged by RPC and then confirmed by the batch or applied by the automatic job.
    ``sudo`` here only writes what the engine just computed, for lines the caller could
    load (``snapshot.carregar`` reads them with the caller's rights); ``company_id`` is
    related to the statement line.
    """
    Sugestao = env['gzc.sugestao'].sudo()
    antigas = Sugestao.search([('statement_line_id', 'in', registros.ids)])
    removidas = len(antigas)
    antigas.unlink()
    Sugestao.create(vals_list)
    return removidas


def remover(env, linhas):
    """Drop the suggestions of ``linhas`` (applied or undone lines: their reservation ends)."""
    if linhas:
        env['gzc.sugestao'].sudo().search([('statement_line_id', 'in', linhas.ids)]).unlink()


def revalidar(env, linhas):
    """Recompute the suggestions of ``linhas`` right before a click-less application.

    Used by the batch confirmation and the automatic job (audit A-1, V25): they never trust
    the stored row, they apply the suggestion recalculated now — and only when it is the same
    proposal the stored one described (same fingerprint), so nothing different from what was
    shown is applied.

    :returns: ``{line_id: (stored fingerprint or '', current gzc.sugestao or empty)}``.
    """
    if not linhas:
        return {}
    Sugestao = env['gzc.sugestao']
    antes = {s.statement_line_id.id: s.impressao or ''
             for s in Sugestao.search([('statement_line_id', 'in', linhas.ids)])}
    recalcular(env, linhas=linhas)
    linhas.invalidate_recordset(['gzc_sugestao_id', 'gzc_sugestao_ids'])
    agora = {s.statement_line_id.id: s
             for s in Sugestao.search([('statement_line_id', 'in', linhas.ids)])}
    return {linha.id: (antes.get(linha.id, ''), agora.get(linha.id, Sugestao))
            for linha in linhas}


def recalcular(env, linhas=None, journal=None):
    """Recompute the suggestions of ``linhas`` (recordset), or of the pending lines
    of ``journal``, or of the pending lines of ``env.companies``."""
    if linhas is not None:
        if not linhas:
            return {'linhas': 0, 'sugestoes': 0, 'removidas': 0, 'empresas_lote_grande': [],
                    'externas_recalculadas': []}
        return _recalcular(env, [('id', 'in', linhas.ids)])
    return _recalcular(env, dominio_pendentes(env, journal))


# ----------------------------------------------------------------- cron job
class GzcSugestaoCron(models.Model):
    """Hosts the scheduled job ``gzc_sugerir_pendentes`` (decisao_admin §2.8 item 1).

    Triggered by ``ir.cron._trigger()`` after an import, a rule save or a
    learning rebuild, and hourly.  It recalculates, in batches of 200, the
    pending lines of each company without a suggestion, with a suggestion of
    another engine version, or computed before the company's watermark:
    ``max(write_date)`` of the posted journal items on reconcilable accounts
    (any reconciliation or posting moves it forward).
    """
    _inherit = 'gzc.sugestao'

    @api.model
    def _gzc_marcas_dagua(self):
        """``{company_id: max(write_date)}`` of posted items on reconcilable accounts."""
        grupos = self.env['account.move.line']._read_group(
            [('account_id.reconcile', '=', True), ('parent_state', '=', 'posted')],
            ['company_id'], ['write_date:max'])
        return {company.id: marca for company, marca in grupos if marca}

    @api.model
    def _gzc_dominio_desatualizadas(self):
        """Pending lines whose suggestion is missing, of another engine version or
        older than their company's watermark."""
        termos = [Domain('gzc_sugestao_ids', '=', False),
                  Domain('gzc_sugestao_ids.versao_motor', '!=', pacote_motor.VERSAO_MOTOR)]
        for company_id, marca in sorted(self._gzc_marcas_dagua().items()):
            termos.append(Domain('company_id', '=', company_id)
                          & Domain('gzc_sugestao_ids.calculada_em', '<', marca))
        return Domain([('gzc_estado', '=', 'pendente'), ('amount', '!=', 0)]) & Domain.OR(termos)

    @api.model
    def _gzc_sugerir_lote(self, limite=LOTE_CRON):
        """Recalculate one batch of out-of-date pending lines; returns ``(done, remaining, ids)``."""
        StLine = self.env['account.bank.statement.line']
        dominio = self._gzc_dominio_desatualizadas()
        linhas = StLine.search(dominio, order='company_id, id', limit=limite)
        if not linhas:
            return 0, 0, []
        recalcular(self.env, linhas=linhas)
        restantes = StLine.search_count(dominio) if len(linhas) == limite else 0
        return len(linhas), restantes, linhas.ids

    @api.model
    def _cron_gzc_sugerir_pendentes(self):
        Cron = self.env['ir.cron']
        vistas = set()
        while True:
            feitas, restantes, ids = self._gzc_sugerir_lote()
            _logger.info("gzc_sugerir_pendentes: %s lines, %s remaining", feitas, restantes)
            novas = set(ids) - vistas
            vistas.update(ids)
            tempo = Cron._commit_progress(feitas, remaining=restantes)
            # ``novas`` guards against a line that stays out of date after recalculation.
            if not restantes or not novas or tempo <= 0:
                break
