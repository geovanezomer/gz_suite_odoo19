# -*- coding: utf-8 -*-
"""Explicit rules: preview, save and the ready-made Brazilian rules (decisao_admin §2.4, §2.7, §3.3 L3).

* :func:`previa` — what a rule *would* do, before it exists: the lines
  reconciled in the last 12 months that it catches (and whether they were
  booked to the same account), the pending lines it catches, the other rules
  that catch the same lines, and whether its key is generic.  Read only.
  It evaluates with **the engine's own evaluator** (``motor.regras.casa`` +
  ``motor.regras.rateio`` on :class:`~..motor.tipos.LinhaExtrato` built by
  ``services.snapshot``): there is no second matching logic here.
* :func:`salvar` — creates one ``account.reconcile.model`` per marked company
  (the account is looked up **by code** in each company), only with a valid
  preview token for the **same** values, never for a generic key; automated
  rules only for a Manager; idempotent per ``chave``; optionally recomputes
  the suggestions of the pending lines the rule catches (the real automatic
  application is the T13 cron's job).
* :func:`ativar_regras_br` — the "Activate ready-made rules for Brazilian
  banks" button: manual, suggest-only, tax-free rules in the current company,
  each account resolved by code (skipped with a warning when missing).

Preview token: ``<expiry>.<hmac-sha256>`` of the canonical JSON of the values
plus the user id, keyed with ``database.secret`` — deterministic, nothing
stored, valid for :data:`VALIDADE_TOKEN` seconds.

Values (``vals``) accepted by both functions (§2.4)::

    {"linha_id": 12,                       # optional: origin line
     "nome": "Bank fees",
     "condicoes": {"texto": "TARIFA PACOTE" | {"op": "contains"|"not_contains"|"match_regex",
                                               "valor": "..."},
                   "sentido": "entrada"|"saida"|"ambos",
                   "valor": {"op": "lower"|"greater"|"between", "min": 0.0, "max": 0.0},
                   "journal_ids": [..], "documento": "12.345.678/0001-95",
                   "partner_ids": [..]},
     "acao": {"linhas": [{"account_id": 77, "partner_id": 9, "product_id": null,
                          "amount_type": "percentage", "amount_string": "100",
                          "analytic": {"12": 100}, "rotulo": "", "tax_ids": []}]},
     "destino": "sugerir"|"pronto", "trigger": "manual"|"auto_reconcile",
     "company_ids": [1, 7], "sequence": 10}

No ``sudo`` except to read ``database.secret``.
"""
import dataclasses
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError

from ..motor import normalizar
from ..motor import regras as motor_regras
from . import canais
from . import contexto as svc_contexto
from . import snapshot
from . import sugestoes as svc_sugestoes

_logger = logging.getLogger(__name__)

GRUPO_OPERADOR = 'gz_conciliacao.group_gzc_operador'
GRUPO_GESTOR = 'gz_conciliacao.group_gzc_gestor'

VALIDADE_TOKEN = 30 * 60
MESES_HISTORICO = 12
MAX_AMOSTRA = 10

CHAVES_VALS = frozenset({'linha_id', 'nome', 'condicoes', 'acao', 'destino', 'trigger',
                         'company_ids', 'sequence'})
CHAVES_CONDICOES = frozenset({'texto', 'sentido', 'valor', 'journal_ids', 'documento',
                              'partner_ids'})
CHAVES_LINHA = frozenset({'account_id', 'partner_id', 'product_id', 'amount_type',
                          'amount_string', 'analytic', 'rotulo', 'tax_ids'})
OPS_TEXTO = ('contains', 'not_contains', 'match_regex')
OPS_VALOR = ('lower', 'greater', 'between')
AMOUNT_TYPES = ('fixed', 'percentage', 'percentage_st_line', 'regex')
SENTIDOS = ('entrada', 'saida', 'ambos')
DESTINOS = ('sugerir', 'pronto')
TRIGGERS = ('manual', 'auto_reconcile')

#: Prefix of ``gzc_chave`` of the ready-made Brazilian rules (one per company).
PREFIXO_BR = 'regra_br:'

#: Ready-made rules (port of ``gz_financeiro_br`` ``gz.regras.conciliacao``).
#: ``codigos``: account codes tried in order (Convsul chart, l10n_br based);
#: override per database with the system parameter
#: ``gz_conciliacao.regras_br.<codigo>`` = "code1,code2".
#: Regexes run on the raw bank text with ``re.IGNORECASE`` (motor.regras).
#: Left out on purpose from the old wizard: "DEB.CTA"/"CED." (any direct debit),
#: "RESGATE"/"CDB" (principal coming back is not income) and
#: "DARF/GPS/FGTS/INSS" (each guide settles a different liability).
REGRAS_BR = (
    {'codigo': 'tarifa', 'sequence': 10, 'sentido': 'saida',
     'regex': r'\bTARIFA|\bTAR\b|CESTA DE SERV|PACOTE (DE )?SERV|MANUTEN',
     'codigos': ('3.01.01.09.03.01',)},
    {'codigo': 'iof', 'sequence': 20, 'sentido': 'saida',
     'regex': r'\bIOF\b',
     'codigos': ('3.01.01.09.03.01',)},
    {'codigo': 'juros', 'sequence': 30, 'sentido': 'saida',
     'regex': r'\bJUROS\b|\bENCARGOS?\b|\bMORA\b',
     'codigos': ('3.01.01.09.03.01',)},
    {'codigo': 'rendimento', 'sequence': 40, 'sentido': 'entrada',
     'regex': r'\bRENDIMENTOS?\b|\bREND\b',
     'codigos': ('3.01.01.09.02.01',)},
    {'codigo': 'das', 'sequence': 50, 'sentido': 'saida',
     'regex': r'\bDAS\b|SIMPLES NACIONAL|PGDAS',
     'codigos': ('2.01.01.09.28',)},
)


# =============================================================================
# Helpers
# =============================================================================

def _e_gestor(env):
    return env.su or env.user.has_group(GRUPO_GESTOR)


def _exigir_operador(env):
    if not (env.su or env.user.has_group(GRUPO_OPERADOR)):
        raise AccessError(env._(
            "Creating reconciliation rules needs the Reconciliation Operator role. Ask a "
            "Manager to grant it to you."))


def _ids(valores):
    resultado = []
    for valor in valores or ():
        if isinstance(valor, bool) or not isinstance(valor, int):
            try:
                valor = int(valor)
            except (TypeError, ValueError):
                return None
        resultado.append(valor)
    return sorted(set(resultado))


def _id(valor):
    if valor in (None, False, ''):
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return False


def _float(valor):
    if valor in (None, False, ''):
        return 0.0
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _conta_por_codigo(env, company, codigo):
    """Account with ``codigo`` usable in ``company`` (first one), or an empty recordset."""
    if not codigo:
        return env['account.account']
    Conta = env['account.account'].with_company(company)
    return Conta.search([('code', '=', codigo), *Conta._check_company_domain(company)],
                        order='id', limit=1)


def _texto_linha(linha):
    return (linha.texto or linha.texto_bruto or '')[:120]


def _resumo_linha(linha, company):
    return {'id': linha.id, 'data': fields.Date.to_string(linha.data),
            'historico': _texto_linha(linha), 'valor': linha.valor / 100.0,
            'empresa': {'id': company.id, 'nome': company.display_name}}


# =============================================================================
# Normalization and validation (shared by previa and salvar)
# =============================================================================

class _Normalizado:
    """Validated values; ``erros`` blocks saving, ``avisos`` does not."""

    def __init__(self, env):
        self.env = env
        self.erros = []
        self.avisos = []
        self.linha = env['account.bank.statement.line']
        self.empresas = env['res.company']
        self.origem = env['res.company']
        self.nome = ''
        self.sequence = 10
        self.sentido = 'ambos'
        self.texto_op = None
        self.texto_param = ''
        self.valor_op = None
        self.valor_min = 0.0
        self.valor_max = 0.0
        self.journals = env['account.journal']
        self.documento = None
        self.partner_ids = []
        self.linhas = []       # [{conta (origin), partner_id, product_id, amount_type, ...}]
        self.contas = {}       # company_id -> [account per line]
        self.destino = 'sugerir'
        self.trigger = 'manual'
        self.usa_imposto = False
        self.generica = False

    def erro(self, texto):
        self.erros.append(texto)


def _normalizar(env, vals):
    n = _Normalizado(env)
    _ = env._
    if not isinstance(vals, dict):
        n.erro(_("The rule values are missing. Reload the screen and try again."))
        return n
    desconhecidas = sorted(set(vals) - CHAVES_VALS)
    if desconhecidas:
        n.erro(_("Unknown rule field(s): %(campos)s. Reload the screen and try "
                   "again.", campos=", ".join(desconhecidas)))
    condicoes = vals.get('condicoes') or {}
    acao = vals.get('acao') or {}
    if not isinstance(condicoes, dict) or not isinstance(acao, dict):
        n.erro(_("The rule conditions and action must be objects. Reload the screen "
                   "and try again."))
        return n
    desconhecidas = sorted(set(condicoes) - CHAVES_CONDICOES)
    if desconhecidas:
        n.erro(_("Unknown rule condition(s): %(campos)s. Reload the screen and try "
                   "again.", campos=", ".join(desconhecidas)))

    # ---------------------------------------------------------- origin line
    linha_id = _id(vals.get('linha_id'))
    if linha_id is False:
        n.erro(_("The origin bank line is not valid. Reload the queue and create the "
                   "rule from the line again."))
    elif linha_id:
        linha = env['account.bank.statement.line'].browse(linha_id).exists()
        if not linha:
            n.erro(_("The origin bank line no longer exists. Reload the queue."))
        else:
            company = linha.sudo().company_id
            if not env.su and company.id not in env.user._get_company_ids():
                raise AccessError(_(
                    "The bank line belongs to %(company)s, which you cannot access. Ask a "
                    "Manager.", company=company.display_name))
            n.linha = linha.with_company(company)

    # ------------------------------------------------------------ companies
    company_ids = _ids(vals.get('company_ids'))
    if company_ids is None:
        n.erro(_("The companies of the rule are not valid. Reload the screen and "
                   "choose them again."))
        company_ids = []
    if not company_ids:
        company_ids = [n.linha.company_id.id if n.linha else env.company.id]
    permitidas = set(env.user._get_company_ids())
    sem_acesso = [cid for cid in company_ids if not env.su and cid not in permitidas]
    if sem_acesso:
        raise AccessError(_(
            "You cannot create rules in a company you have no access to. Untick it or ask a "
            "Manager."))
    n.empresas = env['res.company'].browse(company_ids).exists()
    if not n.empresas:
        n.erro(_("Choose at least one company for the rule."))
    if n.linha and n.linha.company_id in n.empresas:
        n.origem = n.linha.company_id
    elif env.company in n.empresas:
        n.origem = env.company
    else:
        n.origem = n.empresas[:1]

    # --------------------------------------------------------------- simple
    n.nome = (vals.get('nome') or '').strip()
    sequence = _id(vals.get('sequence'))
    if sequence is False:
        n.erro(_("The rule order (sequence) must be a whole number."))
    elif sequence is not None:
        n.sequence = sequence
    n.destino = vals.get('destino') or 'sugerir'
    if n.destino not in DESTINOS:
        n.erro(_("Unknown rule outcome %(valor)s. Choose Suggest or Ready.", valor=n.destino))
    n.trigger = vals.get('trigger') or 'manual'
    if n.trigger not in TRIGGERS:
        n.erro(_("Unknown rule trigger %(valor)s. Choose manual or automated.", valor=n.trigger))
    elif n.trigger == 'auto_reconcile' and not _e_gestor(env):
        n.erro(_("Only a Reconciliation Manager can create automated rules. Keep the rule "
                 "manual, or ask a Manager."))

    # ----------------------------------------------------------- conditions
    n.sentido = condicoes.get('sentido') or 'ambos'
    if n.sentido not in SENTIDOS:
        n.erro(_("Unknown direction %(valor)s. Choose incoming, outgoing or both.", valor=n.sentido))
    texto = condicoes.get('texto')
    if isinstance(texto, dict):
        n.texto_op = texto.get('op') or 'contains'
        n.texto_param = (texto.get('valor') or texto.get('param') or '').strip()
    elif texto:
        n.texto_op, n.texto_param = 'contains', str(texto).strip()
    if n.texto_op and n.texto_op not in OPS_TEXTO:
        n.erro(_("Unknown text condition %(valor)s. Choose contains, does not "
                   "contain or matches a pattern.", valor=n.texto_op))
    if n.texto_op and not n.texto_param:
        n.texto_op = None
    if n.texto_op == 'match_regex' and not motor_regras.regex_valida(n.texto_param):
        n.erro(_("The text pattern is not a valid regular expression (or is longer than "
                 "%(max)s characters). Correct it.", max=motor_regras.MAX_REGEX))

    valor = condicoes.get('valor') or {}
    if valor:
        if not isinstance(valor, dict):
            n.erro(_("The amount condition is not valid. Choose the condition and type "
                     "the amounts again."))
        else:
            n.valor_op = valor.get('op') or None
            n.valor_min, n.valor_max = _float(valor.get('min')), _float(valor.get('max'))
            if n.valor_op and n.valor_op not in OPS_VALOR:
                n.erro(_("Unknown amount condition %(valor)s. Choose lower than, greater "
                         "than or between.", valor=n.valor_op))
            if n.valor_min is None or n.valor_max is None:
                n.erro(_("The amount limits must be numbers, e.g. 1500.00. Correct them."))
                n.valor_min, n.valor_max = 0.0, 0.0
            elif n.valor_op == 'between' and n.valor_min > n.valor_max:
                n.erro(_("The minimum amount is above the maximum. Swap them."))

    journal_ids = _ids(condicoes.get('journal_ids'))
    if journal_ids is None:
        n.erro(_("The journals of the rule are not valid. Reload the screen and "
                   "choose them again."))
    elif journal_ids:
        n.journals = env['account.journal'].browse(journal_ids).exists()
        if len(n.journals) != len(journal_ids) or any(
                j.type not in ('bank', 'cash', 'credit') for j in n.journals):
            n.erro(_("Choose only bank, cash or credit card journals."))
        for company in n.empresas:
            if not n.journals.filtered(lambda j, c=company: j.company_id == c):
                n.erro(_("None of the chosen journals belongs to %(company)s. Choose a journal "
                         "of that company or untick it.", company=company.display_name))

    documento = normalizar.limpar_documento(condicoes.get('documento') or '')
    if documento:
        if normalizar.documento_valido(documento):
            n.documento = documento
        else:
            n.erro(_("%(doc)s is not a valid CNPJ or CPF. Check the digits.", doc=documento))
    partner_ids = _ids(condicoes.get('partner_ids'))
    if partner_ids is None:
        n.erro(_("The partners of the rule are not valid. Reload the screen and "
                   "choose them again."))
    else:
        n.partner_ids = env['res.partner'].browse(partner_ids).exists().ids

    # --------------------------------------------------------------- action
    linhas = acao.get('linhas') or []
    if not linhas:
        n.erro(_("Choose the account the rule posts to."))
    for indice, item in enumerate(linhas, 1):
        _normalizar_linha(env, n, indice, item)
    if not n.nome:
        n.nome = n.texto_param[:60] or (n.linhas[0]['conta'].display_name if n.linhas else '')

    _resolver_contas(env, n)
    n.generica = generica(n.texto_op, n.texto_param, n.documento, n.partner_ids)
    if n.generica:
        n.erro(_(
            "The rule is too generic: the bank text alone (e.g. \"PIX ENVIADO\") does not "
            "identify who was paid. Add a distinctive word of the name, the CNPJ/CPF or a "
            "partner."))
    return n


def _normalizar_linha(env, n, indice, item):
    _ = env._
    if not isinstance(item, dict):
        n.erro(_("Line %(n)s of the rule is not valid. Choose its account and amount "
                   "again.", n=indice))
        return
    desconhecidas = sorted(set(item) - CHAVES_LINHA)
    if desconhecidas:
        n.erro(_("Unknown field(s) in line %(n)s: %(campos)s. Reload the screen and "
                   "try again.", n=indice,
                 campos=", ".join(desconhecidas)))
    if item.get('tax_ids'):
        n.usa_imposto = True
        n.erro(_("Line %(n)s uses taxes: taxes on direct posting arrive in Phase 2, and the "
                 "engine would ignore this rule. Remove the taxes.", n=indice))
    conta_id = _id(item.get('account_id'))
    conta = env['account.account'].browse(conta_id).exists() if conta_id else None
    if not conta:
        n.erro(_("Choose the account of line %(n)s.", n=indice))
        return
    Conta = env['account.account']
    if n.origem and not Conta.search_count(
            [('id', '=', conta.id), *Conta._check_company_domain(n.origem)], limit=1):
        n.erro(_("The account %(conta)s of line %(n)s is not available in %(company)s. "
                 "Choose another account or untick the company.",
                 conta=conta.display_name, n=indice, company=n.origem.display_name))
        return
    if conta.account_type in ('asset_receivable', 'liability_payable'):
        n.avisos.append(_(
            "Line %(n)s posts to a receivable/payable account: open bills are better matched "
            "with \"Match\" than posted by a rule.", n=indice))
    amount_type = item.get('amount_type') or 'percentage'
    amount_string = str(item.get('amount_string') if item.get('amount_string') not in (None, False)
                        else ('100' if amount_type != 'fixed' else '')).strip()
    if amount_type not in AMOUNT_TYPES:
        n.erro(_("Unknown amount type %(valor)s in line %(n)s. Choose fixed amount, "
                   "percentage, percentage of the bank line or pattern.", valor=amount_type, n=indice))
    elif amount_type == 'regex':
        if not motor_regras.regex_valida(amount_string):
            n.erro(_("The amount pattern of line %(n)s is not a valid regular expression. "
                     "Correct it.",
                     n=indice))
    else:
        numero = _float(amount_string)
        if not numero or numero < 0 or (amount_type != 'fixed' and numero > 100):
            n.erro(_("The amount of line %(n)s must be a positive number (a percentage "
                     "between 0 and 100, or a fixed amount like 12.50).", n=indice))
    analytic = item.get('analytic') or {}
    if not isinstance(analytic, dict):
        n.erro(_("The analytic distribution of line %(n)s is not valid. Choose the "
                   "analytic account again.", n=indice))
        analytic = {}
    n.linhas.append({
        'conta': conta,
        'partner_id': _id(item.get('partner_id')) or None,
        'product_id': _id(item.get('product_id')) or None,
        'amount_type': amount_type,
        'amount_string': amount_string,
        'analytic': {str(k): v for k, v in analytic.items()},
        'rotulo': (item.get('rotulo') or '').strip(),
    })


def _resolver_contas(env, n):
    """Each rule account, by its code in the origin company, in each marked company."""
    for company in n.empresas:
        contas = []
        for indice, item in enumerate(n.linhas, 1):
            conta = item['conta']
            if company == n.origem:
                contas.append(conta)
                continue
            codigo = conta.with_company(n.origem).code
            achada = _conta_por_codigo(env, company, codigo)
            if not achada:
                n.erro(env._(
                    "There is no account with code %(codigo)s in %(company)s (line %(n)s). "
                    "Create it there or untick the company.",
                    codigo=codigo or '-', company=company.display_name, n=indice))
                contas = None
                break
            contas.append(achada)
        if contas is not None:
            n.contas[company.id] = contas


def _literal(alternativa):
    """Literal text of one regex alternative (escapes and metacharacters as spaces)."""
    texto = re.sub(r'\\[bBdDsSwWAZ]', ' ', alternativa)
    texto = re.sub(r'\\(.)', r'\1', texto)
    return re.sub(r'[\^\$\.\*\+\?\(\)\[\]\{\}\|]', ' ', texto)


#: Bank texts that identify nobody (audit N-1, V29): a regex matching any of them is generic.
TEXTOS_GENERICOS = (
    'PIX ENVIADO', 'PIX RECEBIDO', 'TED ENVIADA', 'TED RECEBIDA', 'DOC ENVIADO', 'DOC RECEBIDO',
    'PAGAMENTO', 'PAGAMENTO BOLETO', 'PAGTO', 'TRANSF', 'TRANSFERENCIA', 'DEPOSITO', 'SAQUE',
    'COMPRA CARTAO', 'DEBITO AUTOMATICO',
)
#: Texts with no meaning at all: a regex matching one of them matches anything.
TEXTOS_ALEATORIOS = ('QZXW KPLM VBRT', '7319 0042 8851', 'ZK-99 // WQ')


def regex_generica(padrao):
    """True when the regex matches a text that identifies nobody (audit N-1, V29).

    Judged by its **behaviour** with the engine's own evaluator (``motor.regras._regex``,
    ``search`` on the raw text, case-insensitive), not by its spelling: an empty alternative
    (``'X|'``), an optional group (``'(X)?'``), ``'.*'`` or ``'\\w'`` all match the empty
    string, a generic bank text (:data:`TEXTOS_GENERICOS`) or a meaningless one
    (:data:`TEXTOS_ALEATORIOS` plus one drawn at random). An invalid regex is never applied
    by the engine, so it is not judged here.
    """
    rx = motor_regras._regex(padrao or '')
    if rx is None:
        return False
    sorteado = ''.join(secrets.choice('BCDFGHJKLMNPQRSTVWXZ0123456789 ') for _i in range(24))
    return any(rx.search(texto) for texto in ('',) + TEXTOS_GENERICOS + TEXTOS_ALEATORIOS
               + (sorteado,))


def generica(texto_op, texto_param, documento=None, partner_ids=()):
    """True when the rule does not identify a counterparty (decisao_admin D4, §3.1).

    A CNPJ/CPF or a partner always identifies. Otherwise the text must give
    a non-generic key (``motor.normalizar.chave_texto``): ``contains`` on its
    text; ``match_regex`` on **every** top-level alternative **and** by its behaviour
    (:func:`regex_generica`, audit N-1); ``not_contains`` and amount-only rules never
    identify anybody.
    """
    if documento or partner_ids:
        return False
    if texto_op == 'contains':
        return normalizar.chave_texto(texto_param) is None
    if texto_op == 'match_regex':
        alternativas = [a for a in texto_param.split('|') if a.strip()]
        return not alternativas or regex_generica(texto_param) or any(
            normalizar.chave_texto(_literal(a)) is None for a in alternativas)
    return True


# =============================================================================
# Compilation and evaluation (the engine's evaluator)
# =============================================================================

def _centavos(valor):
    return int(round((valor or 0.0) * 100))


def compilar(n, company, regra_id=0):
    """The normalized rule as a ``RegraCompilada`` of ``company`` (None without accounts)."""
    contas = n.contas.get(company.id)
    if not contas:
        return None
    journal_ids = sorted(n.journals.filtered(lambda j: j.company_id == company).ids)
    if n.journals and not journal_ids:
        return None
    return motor_regras.compilar({
        'id': regra_id,
        'company_id': company.id,
        'nome': n.nome,
        'sequence': n.sequence,
        'trigger': n.trigger if n.trigger in TRIGGERS else 'manual',
        'destino': n.destino if n.destino in DESTINOS else 'sugerir',
        'sentido': n.sentido if n.sentido in SENTIDOS else 'ambos',
        'journal_ids': journal_ids,
        'match_amount': n.valor_op if n.valor_op in OPS_VALOR else None,
        'match_amount_min': _centavos(n.valor_min),
        'match_amount_max': _centavos(n.valor_max),
        'match_label': n.texto_op if n.texto_op in OPS_TEXTO else None,
        'match_label_param': n.texto_param,
        'partner_ids': sorted(n.partner_ids),
        'documento': n.documento,
        'mapped_partner_id': None,
        'usa_imposto': False,
        'write_date': '',
        'linhas': [{
            'account_id': conta.id,
            'amount_type': item['amount_type'] if item['amount_type'] in AMOUNT_TYPES
            else 'percentage',
            'amount_string': item['amount_string'] or '100',
            'partner_id': item['partner_id'],
            'product_id': item['product_id'],
            'analytic': item['analytic'],
            'rotulo': item['rotulo'],
        } for item, conta in zip(n.linhas, contas)],
    })


def pega(regra, linha):
    """True if the engine's L3 would apply ``regra`` to ``linha`` (match + split closes)."""
    return (motor_regras.casa(regra, linha, linha.partner_id)
            and motor_regras.rateio(regra, linha) is not None)


def _dominio_base(regra, company):
    dominio = [('company_id', '=', company.id), ('amount', '!=', 0)]
    if regra.journal_ids:
        dominio.append(('journal_id', 'in', list(regra.journal_ids)))
    if regra.sentido == 'entrada':
        dominio.append(('amount', '>', 0))
    elif regra.sentido == 'saida':
        dominio.append(('amount', '<', 0))
    return dominio


def _historico(env, regra, company, contas):
    hoje = fields.Date.context_today(company)
    dominio = _dominio_base(regra, company) + [
        ('is_reconciled', '=', True),
        ('date', '>=', hoje - timedelta(days=30 * MESES_HISTORICO + 5)),
    ]
    registros, linhas = snapshot.carregar(env, dominio)
    por_id = {r.id: r for r in registros}
    alvo = set(contas.ids)
    pegas, iguais, diferentes = [], 0, []
    for linha in linhas:
        if not pega(regra, linha):
            continue
        pegas.append(linha)
        _liquidez, suspensa, outras = por_id[linha.id]._seek_for_lines()
        usadas = (suspensa | outras).account_id
        if set(usadas.ids) == alvo:
            iguais += 1
        else:
            item = _resumo_linha(linha, company)
            item['contas'] = [{'id': c.id, 'nome': c.display_name} for c in usadas]
            diferentes.append(item)
    diferentes.sort(key=lambda d: (d['data'], d['id']), reverse=True)
    return pegas, iguais, diferentes


def _pendentes(env, regra, company):
    dominio = _dominio_base(regra, company) + [('gzc_estado', '=', 'pendente')]
    _registros, linhas = snapshot.carregar(env, dominio)
    return [linha for linha in linhas if pega(regra, linha)]


def _conflitos(env, regra, company, linhas, regra_ids_ignorar=()):
    """Other active rules of the company that catch at least one of ``linhas``."""
    conflitos, com_imposto = [], []
    if not linhas:
        return conflitos, com_imposto
    for outra in svc_contexto.regras_empresa(env, company):
        if outra.id in regra_ids_ignorar or motor_regras.so_mapeamento(outra):
            continue
        avaliada = dataclasses.replace(outra, usa_imposto=False) if outra.usa_imposto else outra
        n = sum(1 for linha in linhas if pega(avaliada, linha))
        if not n:
            continue
        item = {'regra_id': outra.id, 'nome': outra.nome, 'empresa_id': company.id,
                'linhas': n}
        if outra.usa_imposto:
            com_imposto.append(item)
        else:
            item['vence'] = (outra.sequence, outra.id) < (regra.sequence, float('inf'))
            conflitos.append(item)
    return conflitos, com_imposto


# =============================================================================
# Token
# =============================================================================

def _canonico(env, vals):
    return json.dumps({'uid': env.uid, 'vals': vals}, sort_keys=True, default=str,
                      separators=(',', ':'))


def _assinar(env, vals, expira):
    segredo = env['ir.config_parameter'].sudo().get_param('database.secret') or ''
    mensagem = ('%d|%s' % (expira, _canonico(env, vals))).encode()
    return hmac.new(segredo.encode(), mensagem, hashlib.sha256).hexdigest()


def gerar_token(env, vals, agora=None):
    expira = int(agora if agora is not None else time.time()) + VALIDADE_TOKEN
    return '%d.%s' % (expira, _assinar(env, vals, expira)), expira


def token_valido(env, vals, token, agora=None):
    """The token was issued by :func:`previa` for these exact ``vals``, for this user,
    less than :data:`VALIDADE_TOKEN` seconds ago."""
    if not token or not isinstance(token, str) or '.' not in token:
        return False
    texto_expira, assinatura = token.split('.', 1)
    try:
        expira = int(texto_expira)
    except ValueError:
        return False
    agora = int(agora if agora is not None else time.time())
    if expira < agora or expira > agora + VALIDADE_TOKEN:
        return False
    return hmac.compare_digest(assinatura, _assinar(env, vals, expira))


# =============================================================================
# Public API
# =============================================================================

def _env_empresas(env, empresas):
    """Environment whose record rules see exactly the marked companies."""
    if env.su or not empresas:
        return env
    return env(context=dict(env.context, allowed_company_ids=empresas.ids))


def previa(env, vals):
    """Preview of a rule (decisao_admin §2.4 ``regra_previa``). Read only.

    :returns: ``{historico: {total, iguais, diferentes: [≤10], n_diferentes},
        pendentes: {total, amostra: [≤10]}, conflitos: [{regra_id, nome, empresa_id,
        linhas, vence}], regras_com_imposto: [...], generica, usa_imposto, casa_linha,
        empresas: [{id, nome, contas}], erros, avisos, token, token_expira}``.
        ``token`` is ``None`` while there are errors (nothing can be saved).
    """
    _exigir_operador(env)
    n = _normalizar(env, vals)
    envc = _env_empresas(env, n.empresas)
    historico = {'total': 0, 'iguais': 0, 'diferentes': [], 'n_diferentes': 0}
    pendentes = {'total': 0, 'amostra': []}
    conflitos, com_imposto, empresas = [], [], []
    casa_linha = None
    for company in n.empresas:
        company = company.with_env(envc)
        regra = compilar(n, company)
        contas = envc['account.account'].browse([c.id for c in n.contas.get(company.id, [])])
        empresas.append({'id': company.id, 'nome': company.display_name,
                         'contas': [{'id': c.id, 'codigo': c.with_company(company).code,
                                     'nome': c.display_name} for c in contas]})
        if regra is None:
            continue
        pegas, iguais, diferentes = _historico(envc, regra, company, contas)
        abertas = _pendentes(envc, regra, company)
        historico['total'] += len(pegas)
        historico['iguais'] += iguais
        historico['n_diferentes'] += len(diferentes)
        historico['diferentes'].extend(diferentes)
        pendentes['total'] += len(abertas)
        pendentes['amostra'].extend(_resumo_linha(linha, company) for linha in abertas)
        c, ci = _conflitos(envc, regra, company, pegas + abertas)
        conflitos.extend(c)
        com_imposto.extend(ci)
        if n.linha and n.linha.company_id == company:
            _r, linha = snapshot.de_registros(n.linha.with_env(envc))
            casa_linha = bool(linha) and pega(regra, linha[0])
            if casa_linha is False:
                n.avisos.append(env._("The rule does not catch the bank line it was created "
                                      "from. Check the text and the amount."))
    historico['diferentes'] = historico['diferentes'][:MAX_AMOSTRA]
    pendentes['amostra'] = pendentes['amostra'][:MAX_AMOSTRA]
    if com_imposto:
        n.avisos.append(env._(
            "%(n)s existing rule(s) with taxes also catch these lines; the engine ignores them "
            "until Phase 2.", n=len(com_imposto)))
    token, expira = (None, None)
    if not n.erros:
        token, expira = gerar_token(env, vals)
    return {
        'historico': historico,
        'pendentes': pendentes,
        'conflitos': conflitos,
        'regras_com_imposto': com_imposto,
        'generica': n.generica,
        'usa_imposto': n.usa_imposto,
        'casa_linha': casa_linha,
        'empresas': empresas,
        'erros': n.erros,
        'avisos': n.avisos,
        'token': token,
        'token_expira': expira,
    }


def _vals_regra(n, company, chave):
    contas = n.contas[company.id]
    return {
        'name': n.nome,
        'company_id': company.id,
        'sequence': n.sequence,
        'trigger': n.trigger,
        'gzc_destino': n.destino,
        'gzc_sentido': n.sentido,
        'gzc_documento': n.documento or False,
        'gzc_chave': chave,
        'match_journal_ids': [(6, 0, n.journals.filtered(lambda j: j.company_id == company).ids)],
        'match_partner_ids': [(6, 0, n.partner_ids)],
        'match_amount': n.valor_op or False,
        'match_amount_min': n.valor_min if n.valor_op in ('greater', 'between') else 0.0,
        'match_amount_max': n.valor_max if n.valor_op in ('lower', 'between') else 0.0,
        'match_label': n.texto_op or False,
        'match_label_param': n.texto_param if n.texto_op else False,
        'line_ids': [(0, 0, {
            'account_id': conta.id,
            'partner_id': item['partner_id'] or False,
            'gzc_product_id': item['product_id'] or False,
            'amount_type': item['amount_type'],
            'amount_string': item['amount_string'],
            'analytic_distribution': item['analytic'] or False,
            'label': item['rotulo'] or False,
        }) for item, conta in zip(n.linhas, contas)],
    }


def salvar(env, vals, aplicar_pendentes, chave, previa_token):
    """Create the rule, one per marked company (decisao_admin §2.4 ``regra_salvar``).

    :param previa_token: ``token`` returned by :func:`previa` for these same ``vals``.
    :param chave: client UUID; the same key returns the rules already created.
    :returns: ``{regra_ids, aplicadas, repetida}``; ``aplicadas`` = pending lines whose
        suggestion now comes from the new rule (only with ``aplicar_pendentes``).
    """
    _exigir_operador(env)
    if not chave:
        raise UserError(env._("This rule request has no key. Reload the screen and save again."))
    Modelo = env['account.reconcile.model'].with_context(active_test=False)
    feitas = Modelo.search([('gzc_chave', '=', chave)])
    if feitas:
        return {'regra_ids': feitas.ids, 'aplicadas': 0, 'repetida': True}
    if isinstance(vals, dict) and vals.get('trigger') == 'auto_reconcile' and not _e_gestor(env):
        raise AccessError(env._(
            "Only a Reconciliation Manager can create automated rules. Keep the rule manual, "
            "or ask a Manager."))
    if not token_valido(env, vals, previa_token):
        raise UserError(env._(
            "Preview the rule before saving it: the preview is missing, expired (30 minutes) or "
            "was made for different conditions."))
    n = _normalizar(env, vals)
    if n.erros:
        raise UserError("\n".join(n.erros))
    envc = _env_empresas(env, n.empresas)
    regras = envc['account.reconcile.model']
    for company in n.empresas:
        regras |= envc['account.reconcile.model'].with_company(company).create(
            _vals_regra(n, company, chave))
    aplicadas = 0
    if aplicar_pendentes:
        linhas_ids = []
        for company in n.empresas:
            regra = compilar(n, company)
            if regra is not None:
                linhas_ids.extend(linha.id for linha in _pendentes(envc, regra, company))
        if linhas_ids:
            svc_sugestoes.recalcular(envc, linhas=envc['account.bank.statement.line'].browse(
                sorted(set(linhas_ids))))
            aplicadas = envc['gzc.sugestao'].search_count([
                ('statement_line_id', 'in', linhas_ids), ('regra_id', 'in', regras.ids)])
    _logger.info("gzc rules: saved %s in %s companies, %s pending lines suggested",
                 regras.ids, len(n.empresas), aplicadas)
    return {'regra_ids': regras.ids, 'aplicadas': aplicadas, 'repetida': False}


# =============================================================================
# Ready-made Brazilian rules (Settings button)
# =============================================================================

def _nomes_br(env):
    """Translated names of the ready-made rules (literal ``env._`` calls for the .pot)."""
    return {
        'tarifa': env._("Bank fees"),
        'iof': env._("IOF"),
        'juros': env._("Bank interest and charges"),
        'rendimento': env._("Investment income"),
        'das': env._("DAS - Simples Nacional"),
    }


def _codigos_br(env, regra):
    parametro = env['ir.config_parameter'].sudo().get_param(
        'gz_conciliacao.regras_br.%s' % regra['codigo'])
    if parametro:
        return tuple(c.strip() for c in parametro.split(',') if c.strip())
    return regra['codigos']


def ativar_regras_br(env, company):
    """Create the ready-made rules in ``company``: manual, suggest, no taxes.

    Idempotent (``gzc_chave = 'regra_br:<codigo>'`` per company): an existing one,
    even archived or edited, is kept as it is.

    :returns: ``{criadas: [nome], existentes: [nome], puladas: [{nome, codigos}]}``.
    """
    _exigir_operador(env)
    company.ensure_one()
    if not env.su and company.id not in env.user._get_company_ids():
        raise AccessError(env._("You have no access to %(company)s. Select it in the company "
                                "switcher or ask a Manager for access.",
                                company=company.display_name))
    # Internal context (``services.canais``): these fixed, reviewed rules are exempt from the
    # model's "generic rule" check that applies to rules typed by a non-Manager (M-2, V24).
    envc = _env_empresas(env, company)(context=dict(
        _env_empresas(env, company).context, **canais.contexto_regras_internas()))
    Modelo = envc['account.reconcile.model'].with_company(company)
    existentes_por_chave = {
        r.gzc_chave: r for r in Modelo.with_context(active_test=False).search([
            ('company_id', '=', company.id), ('gzc_chave', '=like', PREFIXO_BR + '%')])}
    resultado = {'criadas': [], 'existentes': [], 'puladas': []}
    for regra in REGRAS_BR:
        nome = _nomes_br(env)[regra['codigo']]
        chave = PREFIXO_BR + regra['codigo']
        if chave in existentes_por_chave:
            resultado['existentes'].append(nome)
            continue
        codigos = _codigos_br(env, regra)
        conta = envc['account.account']
        for codigo in codigos:
            conta = _conta_por_codigo(envc, company, codigo)
            if conta:
                break
        if not conta:
            resultado['puladas'].append({'nome': nome, 'codigos': list(codigos)})
            continue
        Modelo.create({
            'name': nome,
            'company_id': company.id,
            'sequence': regra['sequence'],
            'trigger': 'manual',
            'gzc_destino': 'sugerir',
            'gzc_sentido': regra['sentido'],
            'gzc_chave': chave,
            'match_label': 'match_regex',
            'match_label_param': regra['regex'],
            'line_ids': [(0, 0, {'account_id': conta.id, 'label': nome,
                                 'amount_type': 'percentage', 'amount_string': '100'})],
        })
        resultado['criadas'].append(nome)
    _logger.info("gzc ready-made rules: company %s, %s created, %s existing, %s skipped",
                 company.id, len(resultado['criadas']), len(resultado['existentes']),
                 len(resultado['puladas']))
    return resultado
