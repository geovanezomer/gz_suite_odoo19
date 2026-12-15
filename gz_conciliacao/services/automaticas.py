# -*- coding: utf-8 -*-
"""Automatic application of Ready lines from automatic rules (decisao_admin §2.8 item 5; T13).

A line is applied without a human only when **all** hold, re-checked here right before
applying (the suggestion may be minutes old):

* its current suggestion comes from a rule with ``trigger='auto_reconcile'`` (still active, of
  the line's company);
* the suggestion is green (``faixa_motor='verde'``) and shown as Ready (``exibicao='pronto'``),
  without any difference to write off;
* the line is pending (not postponed, not waiting for a pair, not a possible duplicate) and
  ``|amount| <= gzc_teto_pronto``;
* the company's circuit breaker (``gzc_disjuntor_ativo``) is off.

The stored row is never trusted (audit A-1, V25): right before applying, the suggestions of
the eligible lines are **recalculated** (``sugestoes.revalidar``) and a line is applied only when
the recalculated suggestion still meets every condition above **and** is the same proposal the
stored one described (same fingerprint — it covers action, band, display level, rule and
target since engine 2.0.1). A changed suggestion is skipped; the next run applies it if it is
still eligible.

Each line goes through the same kernel as the screen (``aplicador.aplicar``) with
``canal='auto'``, the suggestion's fingerprint (a stale suggestion is refused, not guessed) and
one ``gzc.lote`` of type ``auto`` per run and company; one savepoint per line, so a refused line
never stops the others. The key of each line is derived from the suggestion fingerprint: running
twice applies once.

Chaining with the suggestion job (``gzc_sugerir_pendentes``, T9): see
:class:`GzcSugestaoAutomaticas` at the bottom of this file.
"""
import logging
import uuid

from odoo import api, models
from odoo.exceptions import AccessError, UserError

from . import aplicador, auditoria, sugestoes as svc_sugestoes

_logger = logging.getLogger(__name__)

XMLID_CRON = 'gz_conciliacao.gzc_cron_aplicar_automaticas'


def dominio_candidatas(companies):
    """Suggestions eligible for automatic application (re-checked line by line afterwards)."""
    return [('company_id', 'in', companies.ids), ('exibicao', '=', 'pronto'),
            ('faixa_motor', '=', 'verde'), ('regra_id.trigger', '=', 'auto_reconcile'),
            ('statement_line_id.gzc_estado', '=', 'pendente')]


def _reais(centavos):
    return abs(int(centavos or 0)) / 100.0


def _mapa(pares):
    """``Alvo`` "pares" field as stored in JSON (list of pairs or dict) → dict."""
    if isinstance(pares, dict):
        return dict(pares)
    return {k: v for k, v in (pares or [])}


def decisao_da_sugestao(sugestao):
    """The §2.4 ``decisao`` dict that confirms ``sugestao`` exactly as proposed.

    Amounts of the engine are integer cents (signed like the line); the kernel takes positive
    amounts in currency units (the direction comes from the bank line).
    """
    dados = sugestao.dados or {}
    alvo = dados.get('alvo') or {}
    acao = sugestao.acao
    decisao = {'acao': acao, 'sugestao_impressao': sugestao.impressao or ''}
    if acao == 'casar':
        decisao['aml_ids'] = list(alvo.get('aml_ids') or sugestao.aml_ids.ids)
        decisao['valores'] = {str(k): _reais(v) for k, v in _mapa(alvo.get('valores')).items()}
        decisao['linhas_irmas'] = list(alvo.get('linhas_irmas') or [])
        diferenca = dados.get('diferenca') or {}
        if diferenca.get('valor'):
            decisao['diferenca'] = {'modo': diferenca.get('modo'),
                                    'account_id': diferenca.get('account_id')}
    elif acao == 'lancar':
        decisao['rateio'] = [{
            'account_id': r.get('account_id'),
            'valor': _reais(r.get('valor')),
            'partner_id': r.get('partner_id'),
            'product_id': r.get('product_id'),
            'analytic_distribution': {str(k): v for k, v in _mapa(r.get('analytic')).items()},
            'rotulo': r.get('rotulo') or '',
        } for r in alvo.get('rateio') or []]
    elif acao == 'transferir':
        decisao['journal_destino_id'] = alvo.get('journal_destino_id')
        decisao['linha_par_id'] = alvo.get('linha_par_id')
    elif acao == 'intercompany':
        decisao['company_destino_id'] = alvo.get('company_destino_id')
        decisao['linha_par_id'] = alvo.get('linha_par_id')
    if alvo.get('partner_id'):
        decisao['partner_id'] = alvo['partner_id']
    return decisao


def _motivo_recusa(env, sugestao, company):
    """Why this suggestion must not be applied automatically (None = may apply)."""
    linha = sugestao.statement_line_id
    regra = sugestao.regra_id
    if not regra or regra.trigger != 'auto_reconcile' or not regra.active \
            or (regra.company_id and regra.company_id != company):
        return env._("The rule is no longer automatic.")
    if sugestao.faixa_motor != 'verde' or sugestao.exibicao != 'pronto':
        return env._("The suggestion is not Ready.")
    if ((sugestao.dados or {}).get('diferenca') or {}).get('valor'):
        return env._("The suggestion has a difference: automatic rules never write one off.")
    if sugestao.acao == 'intercompany':
        return env._("Transfers between companies are never applied automatically.")
    if linha.gzc_estado != 'pendente' or linha.is_reconciled:
        return env._("The line is no longer pending.")
    if linha.gzc_possivel_duplicata:
        return env._("The line may be a duplicate.")
    if company.currency_id.compare_amounts(abs(linha.amount), company.gzc_teto_pronto) > 0:
        return env._("The line is above the Ready ceiling.")
    return None


def aplicar_automaticas(env, company, limite=None):
    """Apply the eligible lines of ``company`` (at most ``gzc_lote_max`` per call).

    :param env: superuser (the scheduled job) or a Reconciliation Manager.
    :return: ``{lote_id, feitas: [line ids], puladas: [{id, motivo}], bloqueado, restantes}``;
        ``bloqueado`` is ``'disjuntor'`` when the circuit breaker is on (nothing applied).
    """
    company.ensure_one()
    if not (env.su or env.user.has_group(aplicador.GRUPO_GESTOR)):
        raise AccessError(env._(
            "Running the automatic rules needs the Reconciliation Manager role. Ask a "
            "Manager."))
    company = company.with_env(env)
    company.invalidate_recordset(['gzc_disjuntor_ativo'])
    resultado = {'lote_id': False, 'feitas': [], 'puladas': [], 'bloqueado': None,
                 'restantes': 0}
    if company.gzc_disjuntor_ativo:
        resultado['bloqueado'] = 'disjuntor'
        return resultado
    env = env(context=dict(env.context, allowed_company_ids=[company.id]))
    company = company.with_env(env)
    limite = limite or company.gzc_lote_max or 200
    Sugestao = env['gzc.sugestao']
    dominio = dominio_candidatas(company)
    sugestoes = Sugestao.search(dominio, order='statement_line_id', limit=limite)
    linhas = sugestoes.statement_line_id
    revalidadas = svc_sugestoes.revalidar(env, linhas)   # replaces the rows read above
    lote = None
    for linha in linhas:
        antes, sugestao = revalidadas[linha.id]
        motivo = _motivo_recusa(env, sugestao, company) if sugestao else env._(
            "The suggestion is not Ready.")
        if not motivo and sugestao.impressao != antes:
            motivo = env._("The suggestion changed since it was computed; it is checked again "
                           "in the next run.")
        if motivo:
            resultado['puladas'].append({'id': linha.id, 'motivo': motivo})
            continue
        if lote is None:
            lote = auditoria.obter_lote(env, company, 'auto-%s' % uuid.uuid4(), 'auto')[0]
        chave = 'auto:%s' % (sugestao.impressao or sugestao.id)
        try:
            with env.cr.savepoint():
                saida = aplicador.aplicar(env, linha, decisao_da_sugestao(sugestao), chave,
                                          canal='auto', sugestao=sugestao, lote=lote)
            resultado['feitas'].append(linha.id)
            if saida.get('repetida'):
                _logger.info("gzc automaticas: line %s already applied (same key)", linha.id)
        except UserError as erro:  # AccessError, LockError and SugestaoMudou are UserErrors
            resultado['puladas'].append({'id': linha.id,
                                         'motivo': str(erro.args[0] if erro.args else erro)})
        except Exception as erro:  # noqa: BLE001 - one broken line must not stop the run
            # Only ids and the error type: the message could carry bank data (§2.6 logs).
            _logger.error("gzc automaticas: technical error %s on line %s",
                          type(erro).__name__, linha.id)
            resultado['puladas'].append({'id': linha.id, 'motivo': env._(
                "Technical error; the line stays pending for a person to reconcile.")})
    if lote is not None:
        resultado['lote_id'] = lote.id
        # sudo: the summary of the batch this run just created (operators only read batches).
        lote.sudo().write({'resumo_json': {'feitas': len(resultado['feitas']),
                                           'puladas': len(resultado['puladas'])}})
    if len(sugestoes) == limite:
        restantes = Sugestao.search_count(dominio)
        # Lines refused in this run stay eligible by domain: do not loop on them.
        resultado['restantes'] = max(restantes - len(resultado['puladas']), 0)
    _logger.info("gzc automaticas: company %s, %s applied, %s skipped, batch %s",
                 company.id, len(resultado['feitas']), len(resultado['puladas']),
                 resultado['lote_id'])
    return resultado


def empresas_com_candidatas(env):
    """Companies with at least one suggestion eligible for automatic application."""
    grupos = env['gzc.sugestao']._read_group(
        dominio_candidatas(env['res.company'].search([])), ['company_id'], ['__count'])
    return env['res.company'].browse(sorted(c.id for c, _n in grupos))


# ----------------------------------------------------------------- chaining
class GzcSugestaoAutomaticas(models.Model):
    """Hook on the suggestion job: trigger ``gzc_aplicar_automaticas`` right after it.

    DECISÃO A VALIDAR (T13): chaining by model inheritance of ``_cron_gzc_sugerir_pendentes``
    (T9's file is untouched). This class must be registered **after**
    ``services/sugestoes.py::GzcSugestaoCron`` — ``services/__init__.py`` imports this module
    after ``sugestoes`` — otherwise T9's method, which does not call ``super()``, would hide it.
    ``tests/test_automaticas.py`` checks the chaining. The automatic job is also scheduled
    hourly as a safety net.
    """
    _inherit = 'gzc.sugestao'

    @api.model
    def _cron_gzc_sugerir_pendentes(self):
        resultado = super()._cron_gzc_sugerir_pendentes()
        self._gzc_disparar_automaticas()
        return resultado

    @api.model
    def _gzc_disparar_automaticas(self):
        """Trigger the automatic job if some suggestion is eligible (cheap check)."""
        if not self.search_count(dominio_candidatas(self.env['res.company'].search([])),
                                 limit=1):
            return False
        cron = self.env.ref(XMLID_CRON, raise_if_not_found=False)
        if not cron:
            return False
        cron.sudo()._trigger()
        return True
