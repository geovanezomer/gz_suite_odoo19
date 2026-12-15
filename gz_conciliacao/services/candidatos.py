# -*- coding: utf-8 -*-
"""Open journal items that may settle the statement lines (decisao_admin §3.2).

Per company of the batch, **once**:

* the core's own matching domain
  (``account.bank.statement.line._get_default_amls_matching_domain``, read
  from one representative line of that company);
* ``company_id = <company of the lines>`` **explicitly** — the core domain
  accepts child companies and the cron runs as superuser, so neither the
  record rules nor ``env.companies`` may decide what a line of company A
  sees (defect D-6);
* not the lines of the batch, not the suspense account of their journals;
* ``amount_residual != 0`` and the company currency (no foreign currency in
  Phase 1);
* due-date window ``[min(date) - gzc_janela_antes, max(date) + gzc_janela_depois]``
  (or ``date`` in that window when there is no due date);
* ``order="date_maturity, id"``, safety ceiling of 20 000 items.

Python indexes by absolute cents, partner and CNPJ root serve the API
(manual search) and the tests; the engine receives the plain tuple.

**No ``sudo`` in this file** (static test).
"""
import logging
from collections import namedtuple
from datetime import timedelta

from odoo.fields import Domain
from odoo.tools import SQL

from ..motor import normalizar
from ..motor.tipos import Candidato
from .snapshot import centavos

_logger = logging.getLogger(__name__)

#: Safety ceiling per company and batch (decisao_admin §3.2).
TETO_CANDIDATOS = 20000

TIPOS_TITULO = ('asset_receivable', 'liability_payable')

#: ``move_name``, ``ref`` and ``payment_id`` are stored related fields of the
#: move (``name``, ``ref``, ``origin_payment_id``): no extra query for the move.
CAMPOS_AML = ('company_id', 'account_id', 'move_id', 'partner_id', 'amount_residual',
              'currency_id', 'date_maturity', 'date', 'move_name', 'ref', 'payment_id')

CandidatosEmpresa = namedtuple(
    'CandidatosEmpresa', 'company_id candidatos indice excedeu dominio')
CandidatosEmpresa.__doc__ = """Candidates of one company.

``candidatos``: tuple of :class:`Candidato` ordered by ``(due date, aml_id)``;
``indice``: :class:`IndiceCandidatos`; ``excedeu``: more than
``TETO_CANDIDATOS`` items (the tuple is then empty and the company is
flagged "large batch, use filters"); ``dominio``: the domain used.
"""


class IndiceCandidatos:
    """Lookup tables over a tuple of :class:`Candidato` (all ordered like the input)."""

    __slots__ = ('candidatos', 'por_centavos', 'por_parceiro', 'por_raiz')

    def __init__(self, candidatos):
        self.candidatos = tuple(candidatos)
        por_centavos, por_parceiro, por_raiz = {}, {}, {}
        for cand in self.candidatos:
            por_centavos.setdefault(abs(cand.residual), []).append(cand)
            if cand.partner_id:
                por_parceiro.setdefault(cand.partner_id, []).append(cand)
            if cand.partner_raiz:
                por_raiz.setdefault(cand.partner_raiz, []).append(cand)
        self.por_centavos = {k: tuple(v) for k, v in por_centavos.items()}
        self.por_parceiro = {k: tuple(v) for k, v in por_parceiro.items()}
        self.por_raiz = {k: tuple(v) for k, v in por_raiz.items()}

    @staticmethod
    def compativel(linha, cand):
        """Same sign: an incoming line settles a positive residual (receivable /
        outstanding receipt), an outgoing line a negative one."""
        return (linha.valor > 0) == (cand.residual > 0)

    def do_valor(self, linha, tolerancia=0):
        """Sign-compatible candidates whose ``|residual|`` is within ``tolerancia`` cents."""
        alvo = abs(linha.valor)
        if not tolerancia:
            achados = self.por_centavos.get(alvo, ())
        else:
            achados = [c for k in range(alvo - tolerancia, alvo + tolerancia + 1)
                       for c in self.por_centavos.get(k, ())]
            achados.sort(key=chave_ordem)
        return tuple(c for c in achados if self.compativel(linha, c))

    def do_parceiro(self, linha, partner_id):
        return tuple(c for c in self.por_parceiro.get(partner_id, ())
                     if self.compativel(linha, c))

    def da_raiz(self, linha, raiz):
        return tuple(c for c in self.por_raiz.get(raiz, ()) if self.compativel(linha, c))


def chave_ordem(cand):
    """Deterministic order of candidates: due date (or date), then aml id."""
    return (cand.vencimento or cand.data, cand.aml_id)


def tipo_candidato(aml, account_type):
    if account_type in TIPOS_TITULO:
        return 'titulo'
    if aml.payment_id:
        return 'pagamento'
    return 'transito'


def para_candidato(aml, tipos_conta):
    """One fetched ``account.move.line`` -> :class:`Candidato`.

    :param tipos_conta: ``{account_id: account_type}`` (see :func:`tipos_de_conta`).
    """
    partner = aml.partner_id
    account_type = tipos_conta.get(aml.account_id.id) or ''
    return Candidato(
        aml_id=aml.id,
        move_id=aml.move_id.id,
        company_id=aml.company_id.id,
        account_id=aml.account_id.id,
        tipo=tipo_candidato(aml, account_type),
        residual=centavos(aml.amount_residual),
        data=aml.date,
        vencimento=aml.date_maturity or None,
        account_type=account_type,
        partner_id=partner.id or None,
        partner_nome=partner.name or '',
        partner_vat=normalizar.limpar_documento(partner.vat or '') or None,
        nome_move=aml.move_name or '',
        ref=aml.ref or '',
    )


def contas_suspensas(env, journal_ids):
    """Suspense accounts of the batch journals.

    Plain read of one column of journals the caller already reaches through
    its own statement lines: done in SQL so that it costs one query and no
    journal record-rule evaluation (decisao_admin §3.2 query budget).
    """
    if not journal_ids:
        return []
    linhas = env.execute_query(SQL(
        "SELECT DISTINCT suspense_account_id FROM account_journal"
        " WHERE id = ANY(%s) AND suspense_account_id IS NOT NULL ORDER BY 1",
        list(journal_ids)))
    return [conta for (conta,) in linhas]


def tipos_de_conta(env, account_ids):
    """``{account_id: account_type}`` of the candidates' accounts (already read
    through the candidates themselves), in one SQL query."""
    if not account_ids:
        return {}
    return dict(env.execute_query(SQL(
        "SELECT id, account_type FROM account_account WHERE id = ANY(%s)",
        list(account_ids))))


def dominio_empresa(registros, linhas, config):
    """Candidate domain for the lines of **one** company.

    :param registros: statement lines (recordset) of that company in the batch.
    :param linhas: their :class:`LinhaExtrato` (for the date window).
    :param config: the company's :class:`ConfigEmpresa`.
    """
    company_ids = set(registros.company_id.ids)
    if len(company_ids) != 1:
        raise ValueError("dominio_empresa expects the lines of exactly one company")
    company = registros.company_id
    representante = registros[:1]
    inicio = min(linha.data for linha in linhas) - timedelta(days=config.janela_antes)
    fim = max(linha.data for linha in linhas) + timedelta(days=config.janela_depois)
    suspensas = contas_suspensas(registros.env, registros.journal_id.ids)
    janela = Domain.OR([
        Domain([('date_maturity', '>=', inicio), ('date_maturity', '<=', fim)]),
        Domain([('date_maturity', '=', False), ('date', '>=', inicio), ('date', '<=', fim)]),
    ])
    return Domain.AND([
        Domain(representante._get_default_amls_matching_domain()),
        Domain([
            ('company_id', '=', company.id),
            ('statement_line_id', 'not in', registros.ids),
            ('account_id', 'not in', suspensas),
            ('amount_residual', '!=', 0),
            ('currency_id', '=', company.currency_id.id),
        ]),
        janela,
    ])


def carregar_empresa(registros, linhas, config):
    """Candidates of one company (see :func:`dominio_empresa`)."""
    env = registros.env
    company_id = registros.company_id.id
    dominio = dominio_empresa(registros, linhas, config)
    amls = env['account.move.line'].search_fetch(
        dominio, list(CAMPOS_AML), order='date_maturity, id', limit=TETO_CANDIDATOS + 1)
    if len(amls) > TETO_CANDIDATOS:
        _logger.warning("gzc candidates: company %s has more than %s open items in the "
                        "window of %s lines; suggestions skipped (large batch)",
                        company_id, TETO_CANDIDATOS, len(linhas))
        return CandidatosEmpresa(company_id, (), IndiceCandidatos(()), True, dominio)
    amls.partner_id.fetch(['name', 'vat'])
    tipos_conta = tipos_de_conta(env, amls.account_id.ids)
    candidatos = tuple(sorted((para_candidato(aml, tipos_conta) for aml in amls),
                              key=chave_ordem))
    return CandidatosEmpresa(company_id, candidatos, IndiceCandidatos(candidatos), False, dominio)


def carregar(registros, linhas, configs):
    """Candidates per company of the batch.

    :param registros: statement lines (recordset, any companies).
    :param linhas: their :class:`LinhaExtrato`.
    :param configs: ``{company_id: ConfigEmpresa}``.
    :returns: ``{company_id: CandidatosEmpresa}``; the core domain is computed
        once per company.
    """
    por_empresa = {}
    for linha in linhas:
        por_empresa.setdefault(linha.company_id, []).append(linha)
    resultado = {}
    for company_id in sorted(por_empresa):
        doc = por_empresa[company_id]
        ids = [linha.id for linha in doc]
        regs = registros.browse(ids)
        resultado[company_id] = carregar_empresa(regs, doc, configs[company_id])
    return resultado
