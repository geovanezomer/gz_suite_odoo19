# -*- coding: utf-8 -*-
"""Company context for the engine: policy, rules, patterns, pairs, counterpart lines.

* :func:`config_empresa` — :class:`ConfigEmpresa` from ``res.company.gzc_*``
  (the single source of tolerances, decisao_admin §2.2/§2.7); ``hoje`` is
  ``fields.Date.context_today``.
* :func:`regras_empresa` — active ``account.reconcile.model`` of the company,
  flattened into a dict (:func:`regra_para_dict`) and compiled by
  ``motor.regras`` when it exposes a compiler, else by
  ``RegraCompilada.from_dict`` (same contract).
* :func:`padroes_empresa` — ``services.aprendizado.consultar(env, company)``
  when the learning service provides it (T8), else ``gzc.padrao`` read here.
* :func:`pares_empresa` — active ``gzc.par.empresa`` of the company.
* :func:`linhas_contraparte` — unreconciled lines of bank/cash journals of the
  company and of its paired companies (only those the user can read), within
  ``±transferencia_janela_dias`` and with the exact opposite amount (L1).

No ``sudo`` in this file: every read runs with the caller's rights and an
explicit ``company_id`` in the domain.
"""
import logging
from collections import namedtuple
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError

from ..motor import camadas, normalizar
from ..motor.tipos import ConfigEmpresa, PadraoInfo, ParEmpresa, RegraCompilada
from . import contas as svc_contas, snapshot
from .snapshot import centavos

_logger = logging.getLogger(__name__)

TIPOS_TITULO = ('asset_receivable', 'liability_payable')
TIPOS_LIQUIDEZ = ('asset_cash', 'liability_credit_card')

#: ``res.company`` field -> ``ConfigEmpresa.contas_diferenca`` key.
CONTAS_DIFERENCA = (
    ('tarifa', 'gzc_conta_tarifa_id'),
    ('juros_pagos', 'gzc_conta_juros_pagos_id'),
    ('juros_recebidos', 'gzc_conta_juros_recebidos_id'),
    ('desconto_concedido', 'gzc_conta_desconto_concedido_id'),
    ('desconto_obtido', 'gzc_conta_desconto_obtido_id'),
    ('arredondamento', 'gzc_conta_arredondamento_id'),
)

CAMPOS_REGRA = (
    'name', 'sequence', 'trigger', 'gzc_destino', 'gzc_sentido', 'match_journal_ids',
    'match_amount', 'match_amount_min', 'match_amount_max', 'match_label',
    'match_label_param', 'match_partner_ids', 'gzc_documento', 'mapped_partner_id',
    'can_be_proposed', 'gzc_usa_imposto', 'write_date', 'line_ids', 'gzc_aprovada_por_id',
)
CAMPOS_REGRA_LINHA = ('account_id', 'amount_type', 'amount_string', 'partner_id',
                      'gzc_product_id', 'analytic_distribution', 'label')
CAMPOS_PADRAO = ('sentido', 'tipo', 'tipo_chave', 'chave', 'destino_account_id',
                 'destino_partner_id', 'destino_product_id', 'estado', 'n_pos', 'n_neg',
                 'predominancia', 'ultimo_negativo_em', 'mediana_valor', 'ultima_vez')

Contexto = namedtuple('Contexto', 'config regras padroes pares linhas_contraparte')

try:
    # Owner of "today of the unit" in the Convsul suite (gz_base: pure Python, depends only
    # on ``base``). Imported, not declared as a dependency: this module stays installable on
    # its own (account, mail, web), where the import fails and the old behaviour remains.
    from odoo.addons.gz_base.hoje import agora as _agora_da_unidade, hoje as _hoje_da_unidade
except ImportError:  # pragma: no cover - standalone install without the suite
    _agora_da_unidade = _hoje_da_unidade = None


# ----------------------------------------------------------------- unit day
def hoje_unidade(company, momento=None):
    """The date of ``momento`` (naive UTC datetime; default: now) in the company's unit.

    CONC12 (finding 10): "the operator undoes/corrects only what they did today" is the day of
    the BRANCH, not of the user's browser. The rule has one owner, ``gz_base.hoje.hoje``
    (company partner's time zone, else America/Sao_Paulo); this function only calls it. Without
    the suite (gz_base absent) it falls back to the user's day, the behaviour before CONC12.
    """
    if _hoje_da_unidade is not None:
        return _hoje_da_unidade(company.env, company, momento)
    return fields.Date.context_today(company, momento)  # data-utc: standalone, gz_base absent


def agora_unidade(company, momento=None):
    """Aware datetime of ``momento`` (naive UTC; default now) in the company's unit (same owner
    and fallback as :func:`hoje_unidade`)."""
    momento = momento or fields.Datetime.now()
    if _agora_da_unidade is not None:
        return _agora_da_unidade(company.env, company, momento)
    return fields.Datetime.context_timestamp(company, momento)


# --------------------------------------------------------------------- config
def config_empresa(company, com_historico=True):
    """:class:`ConfigEmpresa` of one company.

    :param com_historico: also compute the habitual categories (90 days) and
        the payment history (12 months); two grouped queries each.
    """
    hoje = fields.Date.context_today(company)
    contas = tuple((natureza, company[campo].id) for natureza, campo in CONTAS_DIFERENCA
                   if company[campo])
    documento = normalizar.limpar_documento(company.vat or '')
    extras = {}
    if com_historico:
        extras = dict(_categorias_habituais(company, hoje), **_historico_pagamentos(company, hoje))
    return ConfigEmpresa(
        company_id=company.id,
        hoje=hoje,
        tol_valor=centavos(company.gzc_tol_valor),
        dif_abs=centavos(company.gzc_dif_abs),
        dif_pct_bp=int(round((company.gzc_dif_pct or 0.0) * 100)),
        janela_antes=company.gzc_janela_antes,
        janela_depois=company.gzc_janela_depois,
        janela_verde=company.gzc_janela_verde,
        teto_pronto=centavos(company.gzc_teto_pronto),
        exigir_parceiro=bool(company.gzc_exigir_parceiro),
        disjuntor_ativo=bool(company.gzc_disjuntor_ativo),
        contas_diferenca=contas,
        conta_transferencia_id=company.transfer_account_id.id or None,
        documentos_empresa=(documento,) if documento else (),
        **extras,
    )


def hash_config(config):
    """SHA-1 of the policy part of a :class:`ConfigEmpresa`: the engine's own
    ``motor.camadas.hash_config`` (day-varying context such as ``hoje`` and the
    habitual categories is left out, so yesterday's suggestion is still "the
    same" today)."""
    return camadas.hash_config(config)


def _categorias_habituais(company, hoje):
    """Up to 3 most used counterpart accounts per direction in the last 90 days.

    Counted on the posted entries of reconciled statement lines (the actual
    outcome of every decision, whatever the channel): incoming money credits
    the counterpart (balance < 0), outgoing money debits it. Technical accounts
    (bank suspense, outstanding receipts/payments, internal transfer, intercompany
    current accounts) are never a category (:func:`contas.contas_tecnicas`).
    """
    AML = company.env['account.move.line']
    tecnicas = svc_contas.contas_tecnicas(company.env, company)
    base = [
        ('company_id', '=', company.id),
        ('parent_state', '=', 'posted'),
        ('date', '>=', hoje - timedelta(days=90)),
        ('statement_line_id.is_reconciled', '=', True),
        ('account_id.account_type', 'not in', TIPOS_TITULO + TIPOS_LIQUIDEZ),
        ('account_id', 'not in', tecnicas.ids),
    ]
    resultado = {}
    for chave, sinal in (('categorias_entrada', '<'), ('categorias_saida', '>')):
        grupos = AML._read_group(base + [('balance', sinal, 0)], ['account_id'], ['__count'],
                                 order='__count desc, account_id', limit=3)
        resultado[chave] = tuple(conta.id for conta, _n in grupos)
    return resultado


def _historico_pagamentos(company, hoje):
    """Partners (and their documents) with >= 2 bank payments applied to an
    invoice/bill in the last 12 months ("document probably missing", §3.3)."""
    AML = company.env['account.move.line']
    grupos = AML._read_group([
        ('company_id', '=', company.id),
        ('parent_state', '=', 'posted'),
        ('date', '>=', hoje - timedelta(days=365)),
        ('statement_line_id', '!=', False),
        ('account_id.account_type', 'in', TIPOS_TITULO),
        ('partner_id', '!=', False),
    ], ['partner_id'], ['__count'], having=[('__count', '>=', 2)], order='partner_id')
    parceiros = company.env['res.partner'].browse([p.id for p, _n in grupos])
    documentos = sorted({doc for doc in (normalizar.limpar_documento(p.vat or '')
                                         for p in parceiros)
                         if normalizar.documento_valido(doc)})
    return {'parceiros_com_historico': tuple(sorted(parceiros.ids)),
            'documentos_com_historico': tuple(documentos)}


# ---------------------------------------------------------------------- rules
def regra_para_dict(regra):
    """``account.reconcile.model`` -> dict in the :class:`RegraCompilada` format, or
    ``None`` when the rule cannot be used by the engine (a non-mapping rule
    with a line without account)."""
    linhas = []
    mapeamento = regra.mapped_partner_id
    for linha in regra.line_ids:
        if not linha.account_id:
            if mapeamento:
                continue
            return None
        linhas.append({
            'account_id': linha.account_id.id,
            'amount_type': linha.amount_type,
            'amount_string': linha.amount_string or '',
            'partner_id': linha.partner_id.id or None,
            'product_id': linha.gzc_product_id.id or None,
            'analytic': {str(k): v for k, v in (linha.analytic_distribution or {}).items()},
            'rotulo': linha.label or '',
        })
    return {
        'id': regra.id,
        'company_id': regra.company_id.id,
        'nome': regra.name or '',
        'sequence': regra.sequence,
        'trigger': regra.trigger,
        'destino': regra.gzc_destino,
        'sentido': regra.gzc_sentido,
        'journal_ids': sorted(regra.match_journal_ids.ids),
        'match_amount': regra.match_amount or None,
        'match_amount_min': centavos(regra.match_amount_min),
        'match_amount_max': centavos(regra.match_amount_max),
        'match_label': regra.match_label or None,
        'match_label_param': regra.match_label_param or '',
        'partner_ids': sorted(regra.match_partner_ids.ids),
        'documento': regra.gzc_documento or None,
        'mapped_partner_id': mapeamento.id or None,
        'usa_imposto': bool(regra.gzc_usa_imposto),
        'write_date': fields.Datetime.to_string(regra.write_date) or '',
        'linhas': linhas,
        # Audit N-1 (V29): a mapping rule a Manager has not approved never leads to green.
        'aprovada': bool(regra.gzc_aprovada_por_id),
    }


def _compilador():
    """``motor.regras`` compiler when T5 provides one (dict -> RegraCompilada)."""
    try:
        from ..motor import regras as motor_regras
    except ImportError:
        return RegraCompilada.from_dict
    for nome in ('compilar', 'compilar_regra'):
        funcao = getattr(motor_regras, nome, None)
        if callable(funcao):
            return funcao
    return RegraCompilada.from_dict


def regras_empresa(env, company):
    """Active rules of the company usable by the engine, ordered by ``(sequence, id)``.

    Only rules the core itself would propose (``can_be_proposed``: some
    condition, or automatic) and partner-mapping rules: a rule without any
    condition (e.g. the chart's "Internal Transfers" button) would match every
    line.
    """
    Modelo = env['account.reconcile.model']
    regras = Modelo.search_fetch(
        [('company_id', '=', company.id), '|', ('can_be_proposed', '=', True),
         ('mapped_partner_id', '!=', False)],
        list(CAMPOS_REGRA), order='sequence, id')
    regras.line_ids.fetch(list(CAMPOS_REGRA_LINHA))
    compilar = _compilador()
    resultado = []
    for regra in regras:
        dados = regra_para_dict(regra)
        if dados is None:
            _logger.info("gzc context: rule %s skipped (line without account)", regra.id)
            continue
        resultado.append(compilar(dados))
    return tuple(resultado)


# ------------------------------------------------------------------- patterns
def _data(valor):
    if not valor:
        return None
    return valor.date() if hasattr(valor, 'date') else valor


def padrao_para_info(padrao):
    return PadraoInfo(
        id=padrao.id,
        company_id=padrao.company_id.id,
        sentido=padrao.sentido,
        tipo=padrao.tipo,
        tipo_chave=padrao.tipo_chave,
        chave=padrao.chave,
        destino_account_id=padrao.destino_account_id.id or None,
        destino_partner_id=padrao.destino_partner_id.id or None,
        destino_product_id=padrao.destino_product_id.id or None,
        estado=padrao.estado,
        n_pos=padrao.n_pos,
        n_neg=padrao.n_neg,
        predominancia=float(padrao.predominancia or 0.0),
        ultimo_negativo_em=_data(padrao.ultimo_negativo_em),
        mediana_valor=centavos(padrao.mediana_valor) if padrao.mediana_valor else None,
        ultima_vez=_data(padrao.ultima_vez),
    )


def padroes_empresa(env, company):
    """Active learned patterns of the company (T8 service when available)."""
    from . import aprendizado
    consultar = getattr(aprendizado, 'consultar', None)
    if callable(consultar):
        return tuple(consultar(env, company))
    padroes = env['gzc.padrao'].search_fetch(
        [('company_id', '=', company.id), ('estado', '=', 'ativo')],
        list(CAMPOS_PADRAO), order='id')
    return tuple(padrao_para_info(p) for p in padroes)


# ---------------------------------------------------------------------- pairs
def _documento_par(par):
    """CNPJ of the other company; falls back to its partner when the user cannot
    read that company (pairs are read with the caller's rights)."""
    for registro in (par.company_par_id, par.partner_id):
        try:
            documento = registro.vat
        except AccessError:
            continue
        if documento:
            return documento
    return ''


def pares_empresa(env, company):
    pares = env['gzc.par.empresa'].search_fetch(
        [('company_id', '=', company.id), ('active', '=', True)],
        ['company_par_id', 'account_id', 'partner_id'], order='company_par_id, id')
    return tuple(ParEmpresa(
        company_id=company.id,
        company_par_id=par.company_par_id.id,
        account_id=par.account_id.id,
        partner_id=par.partner_id.id or None,
        documento=_documento_par(par),
        ativo=True,
    ) for par in pares)


# --------------------------------------------------------- counterpart lines
def linhas_contraparte(env, company, linhas, pares, config):
    """Unreconciled lines that may be the other side of a transfer (L1).

    Company of the batch + companies of its active pairs; only bank/cash
    journals; the lines of the batch are excluded (the engine already has
    them); date within ``±config.transferencia_janela_dias``; amount equal to
    the exact opposite of a batch line.  Record rules apply (no sudo): a
    paired company the user cannot read contributes nothing.
    """
    if not linhas:
        return ()
    folga = timedelta(days=config.transferencia_janela_dias)
    opostos = sorted({-linha.valor / 100.0 for linha in linhas})
    empresas = sorted({company.id} | {par.company_par_id for par in pares})
    dominio = [
        ('company_id', 'in', empresas),
        ('journal_id.type', 'in', ('bank', 'cash')),
        ('is_reconciled', '=', False),
        ('id', 'not in', [linha.id for linha in linhas]),
        ('date', '>=', min(linha.data for linha in linhas) - folga),
        ('date', '<=', max(linha.data for linha in linhas) + folga),
        ('amount', 'in', opostos),
    ]
    _registros, contraparte = snapshot.carregar(env, dominio)
    return contraparte


# ------------------------------------------------------------------- loading
def carregar(env, company, linhas, config=None):
    """Full :class:`Contexto` of one company for the given batch lines."""
    config = config or config_empresa(company)
    pares = pares_empresa(env, company)
    return Contexto(
        config=config,
        regras=regras_empresa(env, company),
        padroes=padroes_empresa(env, company),
        pares=pares,
        linhas_contraparte=linhas_contraparte(env, company, linhas, pares, config),
    )
