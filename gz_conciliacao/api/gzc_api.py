# -*- coding: utf-8 -*-
"""``gzc.api`` — the ONLY door of the OWL screen and of the MCP bridge (decisao_admin §2.4).

Common rules, enforced by every public method:

1. ``@api.model``; group check first (Operator; Manager where indicated);
2. the company comes **from the statement line**, which must be in
   ``env.companies`` (else an actionable ``AccessError``);
3. the work runs ``with_company(line.company_id)``;
4. never ``sudo`` to read candidates (only to read the *company* of a line
   the user may not see, to explain the refusal);
5. JSON only (no HTML, no recordsets, no dates — ISO strings);
6. every write takes a client ``chave`` and is idempotent;
7. errors say "what happened + what to do". Errors the screen must react
   to carry a stable code in ``exception.context['gzc']['codigo']``
   (serialized by ``odoo.http.serialize_exception`` as ``error.data.context``):
   ``conflict`` (line already reconciled / gone: the screen drops it),
   ``changed`` (the suggestion changed: reload the panel), ``locked``.

Thin layer: the work is done by ``services/`` (snapshot, candidatos,
contexto, sugestoes — T9; aplicador, auditoria — T6; importador — T7;
aprendizado — T8; regras — T11; saldo/métricas — T13; apresentacao and
simulacao — T10).
"""
import ast
import base64
import dataclasses
import binascii
import logging
import re
import time
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, LockError, UserError
from odoo.fields import Domain
from odoo.tools import SQL

from ..motor import normalizar
from ..services import aplicador, apresentacao, aprendizado, auditoria, canais, importador
from ..services import candidatos as svc_candidatos
from ..services import contas as svc_contas
from ..services import contexto as svc_contexto
from ..services import simulacao, sugestoes, versoes
from ..services import snapshot as svc_snapshot

_logger = logging.getLogger(__name__)

GRUPO_OPERADOR = 'gz_conciliacao.group_gzc_operador'
GRUPO_GESTOR = 'gz_conciliacao.group_gzc_gestor'

ABAS = ('pendentes', 'prontos', 'aguardando_par', 'depois', 'feitas', 'revisar', 'completar')
LIMITE_FILA = 80
#: 2611: "Mark all" brings at most this many items of one search.
LIMITE_TODOS = 200
LIMITE_CANDIDATOS = 20
#: Suggestions of the requested page older than this are recalculated (§2.4 ``fila``).
VALIDADE_SUGESTAO = timedelta(minutes=10)
#: Manual search (text or filters) widens the due-date window to this many days.
JANELA_BUSCA_DIAS = 3650
#: Settings action opened by "Configuration pending" (core ``account``).
ACAO_CONFIGURACAO = 'account.action_account_config'
#: Activity type of "leave for later" with a responsible (``mail`` data).
ATIVIDADE_TODO = 'mail.mail_activity_data_todo'

_RE_NUMERO = re.compile(r'^[+-]?\s*(R\$)?\s*[\d.,]+$')
_RE_EXPRESSAO = re.compile(r'^=?[\d.,+\-*/() ]+$')


def _erro(classe, mensagem, codigo, **dados):
    """Exception with a stable code for the screen (``error.data.context.gzc``)."""
    exc = classe(mensagem)
    exc.context = {'gzc': dict(dados, codigo=codigo)}
    return exc


def _numero(texto):
    """'1.181,25' / '1181.25' / '-59,55' / 'R$ 1.181' → float, else ``None``."""
    texto = (texto or '').strip().replace('R$', '').replace(' ', '')
    if not texto or not _RE_NUMERO.match(texto):
        return None
    sinal = -1 if texto.startswith('-') else 1
    texto = texto.lstrip('+-')
    if ',' in texto and '.' in texto:
        decimal = ',' if texto.rfind(',') > texto.rfind('.') else '.'
        milhar = '.' if decimal == ',' else ','
        texto = texto.replace(milhar, '').replace(decimal, '.')
    elif ',' in texto:
        if texto.count(',') > 1:
            return None
        texto = texto.replace(',', '.')
    elif texto.count('.') > 1 or (texto.count('.') == 1 and len(texto.split('.')[1]) == 3):
        texto = texto.replace('.', '')  # pt_BR thousands separator
    try:
        return sinal * float(texto)
    except ValueError:
        return None


_OPERACOES = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
              ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b}


def _avaliar(no):
    """Arithmetic only (+ − × ÷, parentheses, numbers): never ``eval``."""
    if isinstance(no, ast.Expression):
        return _avaliar(no.body)
    if isinstance(no, ast.Constant) and isinstance(no.value, (int, float)) \
            and not isinstance(no.value, bool):
        return float(no.value)
    if isinstance(no, ast.UnaryOp) and isinstance(no.op, (ast.UAdd, ast.USub)):
        valor = _avaliar(no.operand)
        return -valor if isinstance(no.op, ast.USub) else valor
    if isinstance(no, ast.BinOp) and type(no.op) in _OPERACOES:
        return _OPERACOES[type(no.op)](_avaliar(no.left), _avaliar(no.right))
    raise ValueError("not an amount")


def _expressao(texto):
    """Amount typed as '=1500-20' (decisao_admin §2.4 ``buscar_candidatos``), else ``None``."""
    texto = (texto or '').strip()
    if not texto.startswith('=') or len(texto) > 60 or not _RE_EXPRESSAO.match(texto):
        return None
    corpo = texto[1:].replace(',', '.')
    try:
        return round(_avaliar(ast.parse(corpo, mode='eval')), 2)
    except (SyntaxError, ValueError, ZeroDivisionError, RecursionError):
        return None


class GzcApi(models.AbstractModel):
    _name = 'gzc.api'
    _description = 'Bank reconciliation API (screen and MCP)'

    # =================================================================== guards
    @api.model
    def _gzc_exigir(self, grupo=GRUPO_OPERADOR):
        aplicador._exigir_grupo(self.env, grupo)

    @api.model
    def _gzc_gestor(self):
        return aplicador._e_gestor(self.env)

    @api.model
    def _gzc_linha(self, linha_id):
        """The statement line bound to its company, after the company check (rules 2–3)."""
        try:
            linha_id = int(linha_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("Invalid bank line. Reload the queue.")) from None
        linha = self.env['account.bank.statement.line'].browse(linha_id)
        if not linha.exists():
            raise _erro(UserError, self.env._(
                "This bank line no longer exists (it was deleted or its import was undone). "
                "Reload the queue."), 'conflict', linha_id=linha_id)
        return aplicador._linha_da_empresa(self.env, linha)

    @api.model
    def _gzc_linhas(self, linha_ids):
        """Several lines; every company must be selected (else ``AccessError``, nothing done)."""
        if not isinstance(linha_ids, (list, tuple)) or not linha_ids:
            raise UserError(self.env._("Select at least one bank line."))
        ids = []
        for valor in linha_ids:
            try:
                valor = int(valor)
            except (TypeError, ValueError):
                raise UserError(self.env._("Invalid bank line. Reload the queue.")) from None
            if valor not in ids:
                ids.append(valor)
        linhas = self.env['account.bank.statement.line'].browse(ids)
        existentes = linhas.exists()
        # sudo only to read the companies of lines the user may not see.
        for company in existentes.sudo().company_id:
            if not self.env.su and company not in self.env.companies:
                raise AccessError(self.env._(
                    "Some selected bank lines belong to %(company)s, which is not selected in "
                    "the company switcher. Select it and try again.",
                    company=company.display_name))
        return existentes, [i for i in ids if i not in existentes.ids]

    @api.model
    def _gzc_companies(self, company_ids=None):
        """Companies in scope: the requested ones ∩ the selected ones (all selected if empty)."""
        selecionadas = self.env.companies
        if company_ids:
            pedidas = {int(c) for c in company_ids}
            escopo = selecionadas.filtered(lambda c: c.id in pedidas)
            return escopo or selecionadas.browse()
        return selecionadas

    @api.model
    def _gzc_chave(self, chave):
        return aplicador.exigir_chave(self.env, chave)

    @api.model
    def _gzc_sumidas(self, ids):
        """``[{id, motivo}]`` for requested bank lines that no longer exist."""
        return [{'id': i, 'motivo': self.env._("This bank line no longer exists.")} for i in ids]

    # ==================================================================== queue
    @api.model
    def _gzc_dominio_base(self, filtros, companies):
        dominio = Domain([('company_id', 'in', companies.ids), ('amount', '!=', 0)])
        journal_ids = [int(j) for j in (filtros.get('journal_ids') or [])]
        if journal_ids:
            dominio &= Domain('journal_id', 'in', journal_ids)
        periodo = filtros.get('periodo') or {}
        if periodo.get('de'):
            dominio &= Domain('date', '>=', periodo['de'])
        if periodo.get('ate'):
            dominio &= Domain('date', '<=', periodo['ate'])
        busca = (filtros.get('busca') or '').strip()
        if busca:
            termos = [Domain('payment_ref', 'ilike', busca),
                      Domain('partner_id.name', 'ilike', busca)]
            digitos = normalizar.limpar_documento(busca)
            if len(digitos) >= 8 and digitos.isalnum():
                termos.append(Domain('partner_id.vat', 'ilike', digitos))
                termos.append(Domain('payment_ref', 'ilike', digitos))
            valor = _numero(busca)
            if valor is not None:
                termos.append(Domain('amount', 'in', [abs(valor), -abs(valor)]))
            dominio &= Domain.OR(termos)
        return dominio

    @api.model
    def _gzc_aguardando_ids(self, companies):
        """Pending lines whose proposal is an intercompany transfer not applied yet, or a
        transfer waiting for its other end (V12)."""
        if not companies:
            return []
        linhas = self.env.execute_query(SQL(
            """SELECT s.statement_line_id
                 FROM gzc_sugestao s
                 JOIN account_bank_statement_line l ON l.id = s.statement_line_id
                WHERE s.company_id = ANY(%s)
                  AND l.gzc_estado = 'pendente'
                  AND (s.acao = 'intercompany'
                       OR s.dados -> 'evidencias' @> '[{"codigo": "aguardando_par"}]'::jsonb)""",
            companies.ids))
        return [i for (i,) in linhas]

    @api.model
    def _gzc_dominio_aba(self, aba, base, companies, aguardando, filtros):
        if aba == 'pendentes':
            return base & Domain('gzc_estado', '=', 'pendente')
        if aba == 'prontos':
            return base & Domain('gzc_estado', '=', 'pendente') \
                & Domain('gzc_sugestao_ids.exibicao', '=', 'pronto')
        if aba == 'aguardando_par':
            return base & (Domain('gzc_estado', '=', 'aguardando_par')
                           | Domain('id', 'in', aguardando))
        if aba == 'depois':
            return base & Domain('gzc_estado', '=', 'adiada')
        if aba == 'feitas':
            dominio = base & Domain('gzc_estado', '=', 'conciliada')
            desde = filtros.get('feitas_desde')
            if desde:
                ids = self.env['gzc.decisao'].search([
                    ('company_id', 'in', companies.ids), ('create_date', '>=', desde),
                    ('resultado', 'in', aplicador.RESULTADOS_EFETIVOS)]).statement_line_id.ids
                dominio &= Domain('id', 'in', ids)
            return dominio
        if aba == 'completar':
            return base & Domain('gzc_estado', '=', 'conciliada') \
                & Domain('id', 'in', self._gzc_completar_ids(companies))
        raise UserError(self.env._("Unknown queue tab %(aba)s. Reload the screen.", aba=aba))

    @api.model
    def _gzc_completar_ids(self, companies):
        """CONC12: reconciled lines whose nature lines lack product or partner (Complete)."""
        ids = set()
        AML = self.env['account.move.line']
        for company in companies:
            linhas = AML.with_company(company).search(
                svc_contas.dominio_natureza_incompleta(self.env, company)).statement_line_id
            ids.update(linhas.ids)
        return sorted(ids)

    @api.model
    def _gzc_decisoes_revisar(self, companies):
        return self.env['gzc.decisao'].search([
            ('company_id', 'in', companies.ids), ('revisar', '=', True),
            ('revisado_em', '=', False)], order='id desc')

    @api.model
    def fila(self, filtros=None, offset=0, limit=LIMITE_FILA):
        """Queue page (decisao_admin §2.4 ``fila``, §4.1)."""
        inicio = time.monotonic()
        self._gzc_exigir()
        filtros = dict(filtros or {})
        aba = filtros.get('aba') or 'pendentes'
        if aba not in ABAS:
            raise UserError(self.env._("Unknown queue tab %(aba)s. Reload the screen.", aba=aba))
        gestor = self._gzc_gestor()
        if aba == 'revisar' and not gestor:
            self._gzc_exigir(GRUPO_GESTOR)
        offset = max(int(offset or 0), 0)
        limit = min(max(int(limit or LIMITE_FILA), 1), 200)
        companies = self._gzc_companies(filtros.get('company_ids'))
        StLine = self.env['account.bank.statement.line']
        base = self._gzc_dominio_base(filtros, companies)
        aguardando = self._gzc_aguardando_ids(companies)

        decisao_por_linha = {}
        if aba == 'revisar':
            decisoes = self._gzc_decisoes_revisar(companies)
            if filtros.get('journal_ids') or filtros.get('busca') or \
                    (filtros.get('periodo') or {}).get('de') or (filtros.get('periodo') or {}).get('ate'):
                permitidas = set(StLine.search(base & Domain(
                    'id', 'in', decisoes.statement_line_id.ids)).ids)
                decisoes = decisoes.filtered(lambda d: d.statement_line_id.id in permitidas)
            total = len(decisoes)
            pagina = decisoes[offset:offset + limit]
            for decisao in pagina:
                decisao_por_linha.setdefault(decisao.statement_line_id.id, decisao)
            linhas = pagina.statement_line_id
        else:
            dominio = self._gzc_dominio_aba(aba, base, companies, aguardando, filtros)
            ordem = 'internal_index desc, id desc' if aba in ('feitas', 'completar') \
                else 'internal_index, id'
            total = StLine.search_count(dominio)
            linhas = StLine.search(dominio, offset=offset, limit=limit, order=ordem)

        # Recalculate stale or missing suggestions of the page (§2.4).
        if aba not in ('feitas', 'completar') and linhas:
            self._gzc_atualizar_sugestoes(linhas)

        por_estado = dict(StLine._read_group(base, ['gzc_estado'], ['__count']))
        resultado = {
            'linhas': self._gzc_linhas_fila(linhas, aba, decisao_por_linha),
            'total': total,
            'contadores': self._gzc_contadores(base, companies, aguardando, gestor, por_estado),
            'saldo': self._gzc_saldo_fila(filtros, companies, por_estado),
            'config_pendente': self._gzc_config_pendente(companies, gestor),
            'empresas_marcadas': [apresentacao.empresa_dict(c) for c in companies],
        }
        _logger.debug("gzc fila: %s lines, tab %s, %.0f ms", len(linhas), aba,
                      (time.monotonic() - inicio) * 1000)
        return resultado

    @api.model
    def _gzc_atualizar_sugestoes(self, linhas):
        pendentes = linhas.filtered(lambda l: l.gzc_estado == 'pendente')
        if not pendentes:
            return
        limite = fields.Datetime.now() - VALIDADE_SUGESTAO
        atuais = self.env['gzc.sugestao'].search_fetch(
            [('statement_line_id', 'in', pendentes.ids)], ['statement_line_id', 'calculada_em'])
        frescas = {s.statement_line_id.id for s in atuais
                   if s.calculada_em and s.calculada_em >= limite}
        velhas = pendentes.filtered(lambda l: l.id not in frescas)
        if velhas:
            sugestoes.recalcular(self.env, linhas=velhas)

    @api.model
    def _gzc_linhas_fila(self, linhas, aba, decisao_por_linha):
        if not linhas:
            return []
        linhas.fetch(['payment_ref', 'amount', 'currency_id', 'company_id', 'journal_id',
                      'gzc_estado', 'gzc_adiada_ate', 'gzc_adiada_motivo', 'move_id'])
        linhas.move_id.fetch(['date'])
        sugs = self.env['gzc.sugestao'].search([('statement_line_id', 'in', linhas.ids)])
        por_linha = {s.statement_line_id.id: s for s in sugs}
        apres = apresentacao.Apresentador(self.env, sugs)
        efetivas = {}
        if aba in ('feitas', 'revisar', 'completar'):
            # CONC12: the current version (a correction counts; an undone one does not).
            for linha in linhas:
                vigente = aplicador._ultima_decisao_efetiva(self.env, linha)
                if vigente:
                    efetivas[linha.id] = vigente
        saida = []
        for linha in linhas:
            sug = por_linha.get(linha.id)
            item = {
                'id': linha.id,
                'data': apresentacao.iso(linha.date),
                'historico': linha.payment_ref or '',
                'valor': linha.amount,
                'moeda': linha.currency_id.id,
                'empresa': apresentacao.empresa_dict(linha.company_id),
                'estado': linha.gzc_estado,
                'exibicao': sug.exibicao if sug else False,
                'resumo': '',
                'chips': [],
                'acao_principal': {'rotulo': self.env._("Post"), 'acao': 'lancar'},
                'bloqueios': [],
            }
            if sug and linha.gzc_estado in ('pendente', 'aguardando_par'):
                item.update(apres.linha_fila(dict(sug.dados or {}, acao=sug.acao,
                                                  exibicao=sug.exibicao)))
            elif linha.gzc_estado == 'adiada':
                item['resumo'] = self.env._("Postponed until %(data)s", data=linha.gzc_adiada_ate.strftime(
                    '%d/%m')) + (': %s' % linha.gzc_adiada_motivo if linha.gzc_adiada_motivo else '')
            elif linha.gzc_estado == 'pendente':
                item['resumo'] = self.env._("Calculating suggestion…")
            decisao = efetivas.get(linha.id)
            if linha.gzc_estado == 'conciliada':
                item['exibicao'] = False
                item['acao_principal'] = {'rotulo': self.env._("Undo"), 'acao': 'desfazer'}
                item['resumo'] = self.env._("Reconciled by %(user)s", user=decisao.user_id.name) \
                    if decisao else self.env._("Reconciled")
                if decisao and decisao.resultado == 'corrigida':
                    item['resumo'] = self.env._("Corrected by %(user)s", user=decisao.user_id.name)
                if aba == 'completar':
                    item['acao_principal'] = {'rotulo': self.env._("Complete"),
                                              'acao': 'completar'}
            if aba == 'revisar':
                revisar = decisao_por_linha.get(linha.id)
                item['decisao_id'] = revisar.id if revisar else False
                item['motivo_revisar'] = (revisar.motivo_revisar or '') if revisar else ''
            saida.append(item)
        return saida

    @api.model
    def _gzc_contadores(self, base, companies, aguardando, gestor, por_estado):
        StLine = self.env['account.bank.statement.line']
        contadores = {
            'pendentes': por_estado.get('pendente', 0),
            'prontos': StLine.search_count(base & Domain('gzc_estado', '=', 'pendente')
                                           & Domain('gzc_sugestao_ids.exibicao', '=', 'pronto')),
            'aguardando_par': StLine.search_count(
                base & (Domain('gzc_estado', '=', 'aguardando_par') | Domain('id', 'in', aguardando))),
            'depois': por_estado.get('adiada', 0),
            'feitas': por_estado.get('conciliada', 0),
            'completar': StLine.search_count(
                base & Domain('gzc_estado', '=', 'conciliada')
                & Domain('id', 'in', self._gzc_completar_ids(companies))),
        }
        if gestor:
            contadores['revisar'] = self.env['gzc.decisao'].search_count([
                ('company_id', 'in', companies.ids), ('revisar', '=', True),
                ('revisado_em', '=', False)])
        return contadores

    @api.model
    def _gzc_saldo_fila(self, filtros, companies, por_estado):
        saldo = {'banco': False, 'sistema': False, 'diferenca': False, 'data_saldo': False,
                 'journal_id': False,
                 'progresso': {'feitas': por_estado.get('conciliada', 0),
                               'total': sum(por_estado.values())}}
        journal_ids = [int(j) for j in (filtros.get('journal_ids') or [])]
        if len(journal_ids) != 1:
            diarios = self.env['account.journal'].search(
                [('company_id', 'in', companies.ids), ('type', '=', 'bank')], limit=2)
            journal_ids = diarios.ids if len(diarios) == 1 else []
        if len(journal_ids) != 1:
            return saldo
        try:
            from ..services import saldo as svc_saldo
        except ImportError:
            return saldo
        funcao = getattr(svc_saldo, 'saldo', None)
        if not callable(funcao):
            return saldo
        journal = self.env['account.journal'].browse(journal_ids[0]).exists()
        if not journal or journal.company_id not in companies:
            return saldo
        data_ate = (filtros.get('periodo') or {}).get('ate') or fields.Date.context_today(self)
        dados = funcao(journal.with_company(journal.company_id).env, journal,
                       fields.Date.to_date(data_ate)) or {}
        saldo['journal_id'] = journal.id   # T12: the screen asks saldo() for the explanation
        for chave in ('banco', 'sistema', 'diferenca'):
            saldo[chave] = dados.get(chave, False)
        data_saldo = dados.get('data_saldo') or False
        saldo['data_saldo'] = data_saldo if isinstance(data_saldo, str) or not data_saldo \
            else apresentacao.iso(data_saldo)
        return saldo

    @api.model
    def _gzc_config_pendente(self, companies, gestor):
        """One item per missing configuration (single "Configuration pending" banner).

        Companies missing the same thing are merged into one item ("FOR, MFU: ..."), so five
        companies without accounts give two sentences, not ten (and no repeated keys in the UI).
        """
        link = ACAO_CONFIGURACAO if gestor else False
        grupos = {}  # (codigo, contas) -> [company]
        for company in companies:
            faltando = [rotulo for rotulo, campo in (
                (self.env._("bank fees"), 'gzc_conta_tarifa_id'),
                (self.env._("interest paid"), 'gzc_conta_juros_pagos_id'),
                (self.env._("interest received"), 'gzc_conta_juros_recebidos_id'),
                (self.env._("discount granted"), 'gzc_conta_desconto_concedido_id'),
                (self.env._("discount obtained"), 'gzc_conta_desconto_obtido_id'),
            ) if not company[campo]]
            if company.gzc_tol_valor and not company.gzc_conta_arredondamento_id:
                faltando.append(self.env._("rounding"))
            if faltando:
                grupos.setdefault(('contas_diferenca', ', '.join(faltando)), []).append(company)
            if not company.transfer_account_id:
                grupos.setdefault(('conta_transferencia', ''), []).append(company)
        itens = []
        for (codigo, contas), empresas in grupos.items():
            sig = ', '.join(apresentacao.sigla(c) for c in empresas)
            if codigo == 'contas_diferenca':
                texto = self.env._("%(empresa)s: difference accounts not configured (%(contas)s). "
                                   "Differences cannot be written off until a Manager sets them.",
                                   empresa=sig, contas=contas)
            else:
                texto = self.env._("%(empresa)s: no internal transfer account. Transfers between bank "
                                   "accounts are disabled until a Manager sets it.", empresa=sig)
            itens.append({'codigo': codigo, 'empresa_id': empresas[0].id,
                          'empresa_ids': [c.id for c in empresas], 'texto': texto, 'link': link})
        return itens

    # =================================================================== panel
    @api.model
    def detalhe(self, linha_id):
        """Panel of one line (decisao_admin §2.4 ``detalhe``)."""
        self._gzc_exigir()
        linha = self._gzc_linha(linha_id)
        env = linha.env
        sug = linha.gzc_sugestao_id
        if linha.gzc_estado == 'pendente':
            vencida = not sug or not sug.calculada_em \
                or sug.calculada_em < fields.Datetime.now() - VALIDADE_SUGESTAO
            if not vencida and sug.impressao:
                vencida = sugestoes.impressao_vigente(env, sug) != sug.impressao
            if vencida:
                sugestoes.recalcular(env, linhas=linha)
                linha.invalidate_recordset(['gzc_sugestao_id', 'gzc_sugestao_ids'])
                sug = linha.gzc_sugestao_id
        apres = apresentacao.Apresentador(env, sug)
        if sug:
            bloco = apres.sugestao(sug)
            alternativas = apres.alternativas(sug, (sug.dados or {}).get('valor') or 0)
        else:
            bloco = {'acao': 'nenhuma', 'alvo': None, 'diferenca': None, 'faixa': 'nenhuma',
                     'exibicao': 'sem', 'camada': 'nada', 'motivos': [], 'evidencias': [],
                     'bloqueios': [], 'impressao': ''}
            alternativas = []
        return {
            'linha': self._gzc_cabecalho(linha),
            'feita': self._gzc_feita(linha) if linha.is_reconciled else False,
            'sugestao': bloco,
            'alternativas': alternativas[:4],
            'categorias_habituais': self._gzc_categorias(linha),
            'par': self._gzc_par(linha, sug),
            'acoes_permitidas': self._gzc_acoes_permitidas(linha),
        }

    @api.model
    def _gzc_feita(self, linha):
        """CONC12 — what the reconciliation booked (Done tab): the current lines with account,
        product and partner; who, when and through which channel; the versions (timeline, the
        undone ones flagged); what the user may do and the one-tap reasons."""
        env = linha.env
        vigente = aplicador._ultima_decisao_efetiva(env, linha)
        canais = dict(env['gzc.decisao']._fields['canal']._description_selection(env))
        snap = versoes.snapshot(linha)
        natureza = svc_contas.linhas_natureza(linha.move_id)
        autora = versoes.versao_autora(vigente)
        propria = versoes.propria_do_dia(env, autora)          # Correct (SEG-1)
        propria_desfazer = versoes.propria_do_dia(env, vigente)  # Undo of the current version
        gestor = self._gzc_gestor()
        try:
            caminho = versoes.caminho(env, linha, autora)[0]
        except UserError:
            caminho = False
        return {
            'gravado': snap,
            'quem': vigente.user_id.name if vigente else '',
            'quando': apresentacao.iso(vigente.create_date) if vigente else False,
            'quando_txt': versoes._quando(env, linha.company_id, vigente.create_date)
            if vigente else '',
            'canal': canais.get(vigente.canal, vigente.canal) if vigente else '',
            'versao': vigente.resultado if vigente else False,
            'versoes': versoes.linha_do_tempo(env, linha),
            'pode_corrigir': bool(natureza) and caminho is not False and (propria or gestor)
            and not (vigente and vigente.acao in ('transferir', 'intercompany')),
            'pode_desfazer': propria_desfazer or gestor,
            'exige_texto': not propria,
            'exige_texto_desfazer': not propria_desfazer,
            'caminho': caminho,
            'desfazer_volta_versao': bool(vigente and vigente.resultado == 'corrigida'),
            'motivos': versoes.motivos(env),
            'falta': [l['aml_id'] for l in snap['linhas']
                      if l['natureza'] and not (l['product_id'] and l['partner_id'])],
        }

    @api.model
    def _gzc_cabecalho(self, linha):
        texto = linha.payment_ref or ''
        docs = normalizar.extrair_documentos(texto)
        documento = False
        if docs:
            doc = docs[0]
            documento = ('%s.%s.%s/%s-%s' % (doc[:2], doc[2:5], doc[5:8], doc[8:12], doc[12:])
                         if len(doc) == 14 and doc.isdigit() else
                         '%s.%s.%s-%s' % (doc[:3], doc[3:6], doc[6:9], doc[9:])
                         if len(doc) == 11 else doc)
        return {
            'id': linha.id,
            'data': apresentacao.iso(linha.date),
            'historico': texto,
            'valor': linha.amount,
            'moeda': linha.currency_id.id,
            'empresa': apresentacao.empresa_dict(linha.company_id),
            'journal': {'id': linha.journal_id.id, 'nome': linha.journal_id.name},
            'documento': documento,
            'move_id': linha.move_id.id,
            'estado': linha.gzc_estado,
        }

    @api.model
    def _gzc_categorias(self, linha):
        config = svc_contexto.config_empresa(linha.company_id)
        ids = config.categorias_entrada if linha.amount > 0 else config.categorias_saida
        contas = linha.env['account.account'].browse(list(ids)[:3]).exists()
        return [{'id': c.id, 'nome': c.name, 'codigo': c.code} for c in contas]

    @api.model
    def conta_produto(self, linha_id, product_id):
        """Account the product posts to on this line: expense on money out, income on money in.

        Used by the "Post" tab: choosing a product fills its account, so the accounting
        (account) and the management report (product) tell the same story. ``False`` when the
        product has no account of its own (nothing is imposed).
        """
        self._gzc_exigir()
        linha = self._gzc_linha(linha_id)
        try:
            product_id = int(product_id)
        except (TypeError, ValueError):
            return False
        produto = linha.env['product.product'].browse(product_id).exists()
        conta = svc_contas.conta_do_produto(produto, linha.company_id, linha.amount < 0)
        if not conta:
            return False
        conta = conta.with_company(linha.company_id)
        return {'id': conta.id, 'codigo': conta.code, 'nome': conta.name}

    @api.model
    def _gzc_par(self, linha, sug):
        """Other end of a transfer, read with the user's own rights (or ``None``)."""
        par_id = linha.gzc_linha_par_id.id
        if not par_id and sug:
            par_id = ((sug.dados or {}).get('alvo') or {}).get('linha_par_id')
        if not par_id:
            return None
        # sudo only to read the company of the other end.
        empresa_par = self.env['account.bank.statement.line'].sudo().browse(par_id).exists() \
            .company_id
        if not empresa_par:
            return None
        if not self.env.su and empresa_par.id not in self.env.user._get_company_ids():
            return {'linha_id': par_id, 'data': False, 'valor': False, 'historico': '',
                    'empresa': apresentacao.empresa_dict(empresa_par.sudo()), 'journal': False}
        par = self.env['account.bank.statement.line'].with_context(
            allowed_company_ids=list(dict.fromkeys(
                [empresa_par.id] + self.env.companies.ids))).browse(par_id)
        return {
            'linha_id': par.id,
            'data': apresentacao.iso(par.date),
            'valor': par.amount,
            'historico': par.payment_ref or '',
            'empresa': apresentacao.empresa_dict(par.company_id),
            'journal': {'id': par.journal_id.id, 'nome': par.journal_id.name},
        }

    @api.model
    def _gzc_acoes_permitidas(self, linha):
        if linha.gzc_estado == 'conciliada' or linha.is_reconciled:
            return []
        try:
            aplicador._exigir_periodo_aberto(linha.env, linha)
            aplicador._exigir_moeda_empresa(linha.env, linha)
        except UserError:
            return []
        return ['casar', 'lancar', 'transferir']

    # ============================================================== candidates
    @api.model
    def buscar_candidatos(self, linha_id, busca='', filtros=None, offset=0, limit=LIMITE_CANDIDATOS,
                          todos=False):
        """Manual search of open items with the engine's own domain (§2.4, §3.2).

        ``todos`` (2611, "Mark all" and "Cover the amount, oldest first"): every item of the
        same search, from the first, up to ``LIMITE_TODOS`` (oldest due date first) — one
        payment that settles many bills (28 invoices of the same supplier) is marked at once.
        """
        self._gzc_exigir()
        linha = self._gzc_linha(linha_id)
        env = linha.env
        filtros = dict(filtros or {})
        busca = (busca or '').strip()
        config = svc_contexto.config_empresa(linha.company_id, com_historico=False)
        if busca or any(filtros.get(k) for k in ('de', 'ate', 'valor_min', 'valor_max',
                                                  'partner_id')):
            config = dataclasses.replace(config, janela_antes=JANELA_BUSCA_DIAS,
                                         janela_depois=JANELA_BUSCA_DIAS)
        _registros, snap = svc_snapshot.de_registros(linha)
        if not snap:
            return {'candidatos': [], 'total': 0}
        dominio = svc_candidatos.dominio_empresa(linha, snap, config)
        dominio &= Domain('amount_residual', '>' if linha.amount > 0 else '<', 0)
        if busca:
            valor = _expressao(busca)
            if valor is None:
                valor = _numero(busca)
            termos = [Domain('partner_id.name', 'ilike', busca),
                      Domain('move_name', 'ilike', busca),
                      Domain('ref', 'ilike', busca),
                      Domain('name', 'ilike', busca)]
            digitos = normalizar.limpar_documento(busca)
            if len(digitos) >= 8:
                termos.append(Domain('partner_id.vat', 'ilike', digitos))
            if valor is not None:
                termos.append(Domain('amount_residual', 'in', [abs(valor), -abs(valor)]))
                if busca.startswith('='):
                    termos = termos[-1:]
            dominio &= Domain.OR(termos)
        if filtros.get('de'):
            dominio &= Domain('date', '>=', filtros['de'])
        if filtros.get('ate'):
            dominio &= Domain('date', '<=', filtros['ate'])
        if filtros.get('partner_id'):
            dominio &= Domain('partner_id', '=', int(filtros['partner_id']))
        if filtros.get('valor_min') not in (None, False, ''):
            minimo = abs(float(filtros['valor_min']))
            dominio &= Domain('amount_residual', '>=', minimo) if linha.amount > 0 \
                else Domain('amount_residual', '<=', -minimo)
        if filtros.get('valor_max') not in (None, False, ''):
            maximo = abs(float(filtros['valor_max']))
            dominio &= Domain('amount_residual', '<=', maximo) if linha.amount > 0 \
                else Domain('amount_residual', '>=', -maximo)
        AML = env['account.move.line']
        total = AML.search_count(dominio)
        if todos:
            offset, limite = 0, LIMITE_TODOS
        else:
            limite = min(max(int(limit or LIMITE_CANDIDATOS), 1), 100)
        amls = AML.search(dominio, offset=max(int(offset or 0), 0), limit=limite,
                          order='date_maturity, id')
        reservas = self._gzc_reservas(linha, amls)
        apres = apresentacao.Apresentador(env, env['gzc.sugestao'])
        return {'candidatos': [apres.item(aml, reservas.get(aml.id)) for aml in amls],
                'total': total}

    @api.model
    def _gzc_reservas(self, linha, amls):
        if not amls:
            return {}
        outras = linha.env['gzc.sugestao'].search([
            ('company_id', '=', linha.company_id.id), ('aml_ids', 'in', amls.ids),
            ('statement_line_id', '!=', linha.id),
            ('statement_line_id.is_reconciled', '=', False)])
        reservas = {}
        for sug in outras:
            for aml_id in sug.aml_ids.ids:
                if aml_id in amls.ids and aml_id not in reservas:
                    reservas[aml_id] = {'linha_id': sug.statement_line_id.id,
                                        'data': apresentacao.iso(sug.statement_line_id.date)}
        return reservas

    # ================================================================ simulate
    @api.model
    def simular(self, linha_id, decisao):
        """Dry run of ``decisao`` (§2.4 ``simular``): nothing is written."""
        self._gzc_exigir()
        linha = self._gzc_linha(linha_id)
        return simulacao.simular(linha.env, linha, decisao)

    # =================================================================== apply
    @api.model
    def _gzc_canal(self, canal):
        """Channel of a public ``aplicar`` (V28, audit B-4): never a free label of the caller.

        ``ui`` for every client call; ``mcp`` only when the MCP bridge marked the call with its
        internal context (``services.canais``: a Python object no JSON-RPC client can send).
        ``lote``/``classificar``/``auto`` are set by the batch methods and the automatic job
        themselves, never accepted here.
        """
        if canal in (None, False, '', 'ui'):
            return 'ui'
        if canal == 'mcp' and canais.veio_da_ponte_mcp(self.env):
            return 'mcp'
        raise UserError(self.env._("Unknown reconciliation channel %(canal)s. Reload the screen and "
                                   "try again.", canal=canal))

    @api.model
    def aplicar(self, linha_id, decisao, chave, canal='ui'):
        """Book one decision (§2.4 ``aplicar``, D-7). Same key → same result (``repetida``)."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        canal = self._gzc_canal(canal)
        # The bridge marker is read once; it does not travel further down.
        self = self.with_context(**{canais.CHAVE_CANAL: False})  # noqa: PLW0642
        linha = self._gzc_linha(linha_id)
        env = linha.env
        if not aplicador._decisao_da_chave(env, linha, chave):
            try:
                aplicador._exigir_aberta(env, linha)
            except UserError as erro:
                raise _erro(UserError, str(erro.args[0]), 'conflict', linha_id=linha.id) from None
        sugestao = linha.gzc_sugestao_id
        exibicao = sugestao.exibicao if sugestao else False   # the suggestion is removed on apply
        try:
            resultado = aplicador.aplicar(env, linha, decisao, chave, canal=canal,
                                          sugestao=sugestao)
        except aplicador.SugestaoMudou as erro:
            raise _erro(UserError, str(erro.args[0]), 'changed', linha_id=linha.id) from None
        except LockError as erro:
            raise _erro(LockError, str(erro.args[0]), 'locked', linha_id=linha.id) from None
        return {
            'ok': bool(resultado.get('ok')),
            'repetida': bool(resultado.get('repetida')),
            'decisao_id': resultado.get('decisao_id') or False,
            'move_id': resultado.get('move_id') or False,
            'proxima_linha_id': self._gzc_proxima(linha, exibicao),
            'mensagem': resultado.get('mensagem') or '',
        }

    @api.model
    def _gzc_proxima(self, linha, exibicao):
        """Next pending line of the same journal (same display level first)."""
        StLine = linha.env['account.bank.statement.line']
        base = [('journal_id', '=', linha.journal_id.id), ('gzc_estado', '=', 'pendente'),
                ('amount', '!=', 0), ('id', '!=', linha.id)]
        if exibicao:
            mesma = StLine.search(base + [('gzc_sugestao_ids.exibicao', '=', exibicao),
                                          ('internal_index', '>', linha.internal_index)],
                                  order='internal_index, id', limit=1)
            if mesma:
                return mesma.id
        proxima = StLine.search(base + [('internal_index', '>', linha.internal_index)],
                                order='internal_index, id', limit=1) \
            or StLine.search(base, order='internal_index, id', limit=1)
        return proxima.id or False

    @api.model
    def _gzc_lotes(self, linhas, chave, tipo):
        """``{company_id: (gzc.lote, existed)}`` — one batch per company, same key."""
        lotes = {}
        for company in linhas.company_id:
            env_c = linhas.with_company(company).env
            lotes[company.id] = auditoria.obter_lote(
                env_c, company, chave, tipo, resumo={'linha_ids': linhas.filtered(
                    lambda l, c=company: l.company_id == c).ids})
        return lotes

    @api.model
    def _gzc_repetido(self, lotes, ids):
        """Result of an already processed batch, rebuilt from its decisions (no write)."""
        feitas = set()
        for lote, _existia in lotes.values():
            feitas |= {d.statement_line_id.id for d in lote.decisao_ids
                       if d.resultado in aplicador.RESULTADOS_EFETIVOS}
        motivo = self.env._("Not applied in the first run of this batch.")
        primeiro = next(iter(lotes.values()))[0] if lotes else False
        return {
            'lote_id': primeiro.id if primeiro else False,
            'lote_ids': [lote.id for lote, _e in lotes.values()],
            'feitas': [i for i in ids if i in feitas],
            'puladas': [{'id': i, 'motivo': motivo} for i in ids if i not in feitas],
            'repetida': True,
        }

    @api.model
    def _gzc_disjuntor(self, company):
        """Breaker tripped: the stored flag (daily job) or the live evaluation (T13)."""
        if company.gzc_disjuntor_ativo:
            return True
        funcao = getattr(auditoria, 'disjuntor_ativo', None)
        return bool(funcao(company)) if callable(funcao) else False

    @api.model
    def aplicar_lote(self, linha_ids, chave):
        """Confirm Ready lines in batch (§2.4 ``aplicar_lote``, §4.3 flow 3)."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        linhas, sumidas = self._gzc_linhas(linha_ids)
        ids = [int(i) for i in dict.fromkeys(linha_ids)]
        if linhas:
            maximo = min(linhas.sudo().company_id.mapped('gzc_lote_max') or [200])
            if len(ids) > maximo:
                raise UserError(self.env._(
                    "A batch confirms at most %(max)s lines and %(n)s were selected. Confirm them "
                    "in smaller groups.", max=maximo, n=len(ids)))
        presas = [c for c in linhas.company_id if self._gzc_disjuntor(c)]
        if presas:
            raise UserError(self.env._(
                "Batch confirmation is paused for %(empresas)s: recent Ready suggestions were "
                "corrected too often. Confirm the lines one by one, or ask a Manager to review "
                "them in 'To review'.", empresas=', '.join(c.display_name for c in presas)))
        lotes = self._gzc_lotes(linhas, chave, 'confirmar')
        if lotes and all(existia for _lote, existia in lotes.values()):
            return self._gzc_repetido(lotes, ids)

        feitas, puladas = [], self._gzc_sumidas(sumidas)
        por_id = {l.id: l for l in linhas}
        vistas = self._gzc_revalidar(linhas, chave)
        for linha_id in ids:
            linha = por_id.get(linha_id)
            if not linha:
                continue
            linha = linha.with_company(linha.company_id)
            env = linha.env
            lote = lotes[linha.company_id.id][0]
            if aplicador._decisao_da_chave(env, linha, chave):
                feitas.append(linha.id)
                continue
            motivo = self._gzc_motivo_pular(linha, vistas.get(linha.id))
            if motivo:
                puladas.append({'id': linha.id, 'motivo': motivo})
                continue
            sug = linha.gzc_sugestao_id
            try:
                with env.cr.savepoint():
                    aplicador.aplicar(env, linha, apresentacao.decisao_da_sugestao(sug), chave,
                                      canal='lote', sugestao=sug, lote=lote)
                feitas.append(linha.id)
            except UserError as erro:
                puladas.append({'id': linha.id, 'motivo': str(erro.args[0] if erro.args else erro)})
        primeiro = next(iter(lotes.values()))[0] if lotes else False
        return {'lote_id': primeiro.id if primeiro else False,
                'lote_ids': [lote.id for lote, _e in lotes.values()],
                'feitas': feitas, 'puladas': puladas, 'repetida': False}

    @api.model
    def _gzc_revalidar(self, linhas, chave):
        """Recalculate the suggestions of the pending lines of a batch right before applying
        (audit A-1, V25); ``{line_id: fingerprint stored before}``."""
        abertas = linhas.filtered(
            lambda l: l.gzc_estado == 'pendente' and not l.is_reconciled
            and not aplicador._decisao_da_chave(l.env, l, chave))
        return {lid: antes for lid, (antes, _sug) in sugestoes.revalidar(self.env, abertas).items()}

    @api.model
    def _gzc_motivo_pular(self, linha, impressao_vista=None):
        """Revalidation of a Ready line before the batch applies it (``None`` = go).

        ``impressao_vista``: fingerprint of the suggestion stored before the recalculation
        (what the screen showed). The recalculated suggestion must still be Ready **and** be
        the same proposal, else the line is skipped for the user to look at it.
        """
        if linha.gzc_estado != 'pendente' or linha.is_reconciled:
            return self.env._("Already reconciled or postponed.")
        sug = linha.gzc_sugestao_id
        if not sug or sug.exibicao != 'pronto':
            return self.env._("Not Ready any more: open it and check the proposal.")
        if sugestoes.impressao_vigente(linha.env, sug) != sug.impressao or (
                impressao_vista is not None and impressao_vista != sug.impressao):
            return self.env._("Changed since the suggestion (amount, open items, rule or policy): open it "
                     "and check the new proposal.")
        return None

    @api.model
    def classificar_lote(self, linha_ids, rateio, chave):
        """Post several lines without a document to the same account(s) (§2.4)."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        if not isinstance(rateio, (list, tuple)) or not rateio:
            raise UserError(self.env._("Choose the account to post the selected lines to."))
        if len(rateio) > 1 and any(not r.get('percentual') for r in rateio):
            raise UserError(self.env._(
                "To split several lines at once, give each account a percentage (they must add "
                "up to 100)."))
        if len(rateio) > 1 and round(sum(float(r['percentual']) for r in rateio), 2) != 100:
            raise UserError(self.env._("The percentages of the split must add up to 100. Adjust them."))
        linhas, sumidas = self._gzc_linhas(linha_ids)
        ids = [int(i) for i in dict.fromkeys(linha_ids)]
        if linhas:
            maximo = min(linhas.sudo().company_id.mapped('gzc_lote_max') or [200])
            if len(ids) > maximo:
                raise UserError(self.env._(
                    "A batch classifies at most %(max)s lines and %(n)s were selected. Classify "
                    "them in smaller groups.", max=maximo, n=len(ids)))
        lotes = self._gzc_lotes(linhas, chave, 'classificar')
        if lotes and all(existia for _lote, existia in lotes.values()):
            return self._gzc_repetido(lotes, ids)
        # Every pending line is triaged on a suggestion computed now (audit M-1): an old one
        # may predate the bill that this posting would duplicate.
        pendentes = linhas.filtered(lambda l: l.gzc_estado == 'pendente')
        if pendentes:
            sugestoes.recalcular(self.env, linhas=pendentes)
            linhas.invalidate_recordset(['gzc_sugestao_id', 'gzc_sugestao_ids'])

        feitas, puladas = [], self._gzc_sumidas(sumidas)
        por_id = {l.id: l for l in linhas}
        for linha_id in ids:
            linha = por_id.get(linha_id)
            if not linha:
                continue
            linha = linha.with_company(linha.company_id)
            env = linha.env
            if aplicador._decisao_da_chave(env, linha, chave):
                feitas.append(linha.id)
                continue
            if linha.gzc_estado != 'pendente':
                puladas.append({'id': linha.id, 'motivo': self.env._("Already reconciled or postponed.")})
                continue
            sug = linha.gzc_sugestao_id
            motivo = self._gzc_motivo_classificar(linha, sug, rateio)
            if motivo:
                puladas.append({'id': linha.id, 'motivo': motivo})
                continue
            valor = abs(linha.amount)
            itens = []
            for i, r in enumerate(rateio):
                if len(rateio) == 1:
                    parte = valor
                elif i == len(rateio) - 1:
                    parte = linha.currency_id.round(valor - sum(x['valor'] for x in itens))
                else:
                    parte = linha.currency_id.round(valor * float(r['percentual']) / 100.0)
                itens.append({
                    'account_id': r.get('account_id'),
                    'valor': parte,
                    'partner_id': r.get('partner_id') or None,
                    'product_id': r.get('product_id') or None,
                    'analytic_distribution': dict(r.get('analytic_distribution') or {}),
                    'rotulo': r.get('rotulo') or linha.payment_ref or '',
                })
            decisao = {'acao': 'lancar', 'rateio': itens}
            try:
                with env.cr.savepoint():
                    # DECISÃO A VALIDAR: channel 'ui' (an explicit choice of the user for each
                    # selected line), linked to the 'classificar' batch.
                    aplicador.aplicar(env, linha, decisao, chave, canal='ui', sugestao=sug,
                                      lote=lotes[linha.company_id.id][0])
                feitas.append(linha.id)
            except UserError as erro:
                puladas.append({'id': linha.id, 'motivo': str(erro.args[0] if erro.args else erro)})
        primeiro = next(iter(lotes.values()))[0] if lotes else False
        return {'lote_id': primeiro.id if primeiro else False,
                'lote_ids': [lote.id for lote, _e in lotes.values()],
                'feitas': feitas, 'puladas': puladas, 'repetida': False}

    @api.model
    def _gzc_motivo_classificar(self, linha, sug, rateio):
        """Why ``classificar_lote`` must not post ``linha`` directly (``None`` = go).

        Same anti-duplicate guard as the engine (§3.3 L3/L7, audit M-1, V26): a posting
        straight to an account is refused when the line looks like the payment of an open
        bill or invoice — the suggestion matches one, its guard found one ("document
        missing") or proposes one as an option, or an open item of a partner of the split has
        exactly the line's amount — and when it looks like a transfer.
        """
        transferencia = self.env._("Looks like a transfer between bank accounts: use Transfer instead.")
        titulo = self.env._("Looks like the payment of an open bill or invoice: match it instead.")
        if sug and sug.acao in ('transferir', 'intercompany'):
            return transferencia
        dados = (sug.dados or {}) if sug else {}
        if (sug and sug.acao == 'casar') \
                or any((e or {}).get('codigo') == 'documento_faltando'
                       for e in dados.get('evidencias') or []) \
                or any((a or {}).get('acao') == 'casar' for a in dados.get('alternativas') or []):
            return titulo
        parceiros = sorted({int(r['partner_id']) for r in rateio if r.get('partner_id')})
        if parceiros and linha.env['account.move.line'].search_count([
                ('company_id', '=', linha.company_id.id), ('partner_id', 'in', parceiros),
                ('account_id.account_type', 'in', ('asset_receivable', 'liability_payable')),
                ('parent_state', '=', 'posted'), ('reconciled', '=', False),
                ('amount_residual', '=', linha.amount)], limit=1):
            return titulo
        return None

    # ==================================================================== undo
    @api.model
    def desfazer(self, linha_ids, motivo, chave, texto=None, total=False):
        """Undo reconciliations (§2.4 ``desfazer``): Manager for >1 line and automatic ones.

        CONC12: ``motivo`` is a one-tap reason code (``versoes.MOTIVOS``) or a free text;
        ``texto`` the free text required when it is someone else's or another day's work. A
        corrected line goes back to its previous version — unless ``total`` (back to Pending,
        every version together: ``aplicador.desfazer``)."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        linhas, sumidas = self._gzc_linhas(linha_ids)
        resultado = aplicador.desfazer(self.env, linhas, motivo, chave, canal='ui', texto=texto,
                                       total=bool(total))
        recusadas = list(resultado.get('recusadas') or [])
        recusadas += self._gzc_sumidas(sumidas)
        feitas = list(resultado.get('feitas') or [])
        repetidas = list(resultado.get('repetidas') or [])
        return {'feitas': feitas + [i for i in repetidas if i not in feitas],
                'recusadas': recusadas, 'repetidas': repetidas,
                'decisao_ids': list(resultado.get('decisao_ids') or [])}

    @api.model
    def refazer(self, decisao_id, chave):
        """CONC12: Redo what the user has just undone (the few-seconds notice)."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        decisao = self.env['gzc.decisao'].browse(int(decisao_id)).exists()
        if decisao and not self.env.su and decisao.sudo().company_id not in self.env.companies:
            raise AccessError(self.env._(
                "The line belongs to %(company)s, which is not selected in the company "
                "switcher. Select it and try again.", company=decisao.sudo().company_id.name))
        resultado = versoes.refazer(self.env, decisao, chave)
        return {'ok': bool(resultado.get('ok')), 'repetida': bool(resultado.get('repetida')),
                'decisao_id': resultado.get('decisao_id') or False,
                'mensagem': resultado.get('mensagem') or ''}

    # ================================================================= correct
    @api.model
    def corrigir_previa(self, linha_id, alteracoes):
        """CONC12: before → after of a correction and which path it takes (nothing written)."""
        self._gzc_exigir()
        linha = self._gzc_linha(linha_id)
        return versoes.previa(linha.env, linha, alteracoes)

    @api.model
    def corrigir(self, linha_id, alteracoes, motivo, chave, texto=None):
        """CONC12: correct account/product/partner/analytic/label of a reconciled line."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        linha = self._gzc_linha(linha_id)
        try:
            return versoes.corrigir(linha.env, linha, alteracoes, motivo, chave, texto=texto)
        except LockError as erro:
            raise _erro(LockError, str(erro.args[0]), 'locked', linha_id=linha.id) from None

    @api.model
    def completar_lote(self, linha_ids, chave, product_id=None, partner_id=None):
        """CONC12 — Complete queue: fill the blank product/partner of the nature lines of the
        selected reconciled lines (the common case by default; or the chosen product/partner).
        Never overwrites; one savepoint per line."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        linhas, sumidas = self._gzc_linhas(linha_ids)
        feitas, puladas = [], self._gzc_sumidas(sumidas)
        for linha in linhas:
            linha = linha.with_company(linha.company_id)
            if aplicador._decisao_da_chave(linha.env, linha, chave):
                feitas.append(linha.id)
                continue
            if not linha.is_reconciled:
                puladas.append({'id': linha.id, 'motivo': self.env._("Not reconciled.")})
                continue
            try:
                with linha.env.cr.savepoint():
                    res = versoes.completar(linha.env, linha, chave, product_id=product_id,
                                            partner_id=partner_id)
                if res.get('ok'):
                    feitas.append(linha.id)
                else:
                    puladas.append({'id': linha.id, 'motivo': res.get('motivo') or ''})
            except UserError as erro:
                puladas.append({'id': linha.id, 'motivo': str(erro.args[0] if erro.args else erro)})
        return {'feitas': feitas, 'puladas': puladas}

    @api.model
    def dispensar_completar(self, linha_ids, motivo, chave):
        """CONC12 (owner's decision 15/12): dismiss lines from the Complete queue with a reason
        (Manager). One savepoint per line; ``{feitas, puladas}``."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        linhas, sumidas = self._gzc_linhas(linha_ids)
        feitas, puladas = [], self._gzc_sumidas(sumidas)
        for linha in linhas:
            linha = linha.with_company(linha.company_id)
            try:
                with linha.env.cr.savepoint():
                    versoes.dispensar(linha.env, linha, motivo, chave)
                feitas.append(linha.id)
            except UserError as erro:
                puladas.append({'id': linha.id, 'motivo': str(erro.args[0] if erro.args else erro)})
        return {'feitas': feitas, 'puladas': puladas}

    # =================================================================== later
    @api.model
    def adiar(self, linha_ids, ate, motivo, responsavel_id=None, chave=None):
        """Leave lines for later (§2.4 ``adiar``); with a responsible, a To-Do activity."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        linhas, sumidas = self._gzc_linhas(linha_ids)
        try:
            data = fields.Date.to_date(ate)
        except (TypeError, ValueError):
            data = None
        if not data or data <= fields.Date.context_today(self):
            raise UserError(self.env._("Choose a date after today to come back to the line(s)."))
        motivo = (motivo or '').strip()
        if not motivo:
            raise UserError(self.env._("Tell why the line(s) are left for later."))
        responsavel = self.env['res.users']
        if responsavel_id:
            responsavel = self.env['res.users'].browse(int(responsavel_id)).exists()
            if not responsavel:
                raise UserError(self.env._("The chosen responsible user no longer exists. Choose another."))
        Lote = self.env['gzc.lote']
        anteriores = Lote.search([('company_id', 'in', linhas.company_id.ids),
                                  ('chave', '=', chave), ('tipo', '=', 'adiar')])
        if linhas and len(anteriores) == len(linhas.company_id):
            feitas = sorted({i for lote in anteriores
                             for i in (lote.resumo_json or {}).get('feitas', [])})
            return {'feitas': feitas, 'puladas': [], 'repetida': True}

        feitas = []
        puladas = self._gzc_sumidas(sumidas)
        for linha in linhas:
            linha = linha.with_company(linha.company_id)
            if linha.is_reconciled or linha.gzc_estado == 'conciliada':
                puladas.append({'id': linha.id, 'motivo': self.env._("Already reconciled.")})
                continue
            linha.write({'gzc_adiada_ate': data, 'gzc_adiada_motivo': motivo,
                         'gzc_responsavel_id': responsavel.id or False})
            if responsavel:
                linha.move_id.activity_schedule(
                    ATIVIDADE_TODO, date_deadline=data, user_id=responsavel.id,
                    summary=self.env._("Bank line to reconcile"),
                    note=self.env._("%(historico)s (%(valor)s): %(motivo)s",
                           historico=linha.payment_ref or '', valor=linha.amount, motivo=motivo))
            linha.move_id.message_post(
                body=self.env._("Left for later until %(data)s by %(user)s: %(motivo)s",
                       data=fields.Date.to_string(data), user=self.env.user.name, motivo=motivo),
                message_type='comment', subtype_xmlid='mail.mt_note')
            feitas.append(linha.id)
        for company in linhas.company_id:
            if company in anteriores.company_id:
                continue
            auditoria.obter_lote(linhas.with_company(company).env, company, chave, 'adiar', resumo={
                'feitas': [i for i in feitas if linhas.browse(i).company_id == company],
                'ate': fields.Date.to_string(data)})
        return {'feitas': feitas, 'puladas': puladas, 'repetida': False}

    # ================================================================== review
    @api.model
    def marcar_revisado(self, decisao_ids):
        """Manager: mark decisions of the 'To review' queue as reviewed (§2.4)."""
        self._gzc_exigir(GRUPO_GESTOR)
        ids = [int(i) for i in (decisao_ids or [])]
        decisoes = self.env['gzc.decisao'].browse(ids).exists()
        for company in decisoes.sudo().company_id:
            if not self.env.su and company not in self.env.companies:
                raise AccessError(self.env._(
                    "Some decisions belong to %(company)s, which is not selected in the company "
                    "switcher. Select it and try again.", company=company.display_name))
        auditoria.marcar_revisado(self.env, decisoes)
        return {'feitas': decisoes.ids}

    # =================================================================== rules
    @api.model
    def regra_previa(self, vals):
        """Rule preview (§2.4 ``regra_previa``) — delegated to ``services/regras.py`` (T11)."""
        self._gzc_exigir()
        vals = dict(vals or {})
        if vals.get('linha_id'):
            self._gzc_linha(vals['linha_id'])
        from ..services import regras as svc_regras
        return svc_regras.previa(self.env, vals)

    @api.model
    def regra_salvar(self, vals, aplicar_pendentes=False, chave=None, previa_token=None):
        """Save a rule (§2.4 ``regra_salvar``): needs the preview token; automatic → Manager."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        vals = dict(vals or {})
        if previa_token is None:
            previa_token = vals.pop('previa_token', None)
        else:
            vals.pop('previa_token', None)
        # Automatic and Ready rules are a Manager decision (also enforced by the model, M-2).
        if vals.get('trigger') == 'auto_reconcile' or vals.get('destino') in ('automatico', 'pronto'):
            self._gzc_exigir(GRUPO_GESTOR)
        if vals.get('linha_id'):
            self._gzc_linha(vals['linha_id'])
        from ..services import regras as svc_regras
        return svc_regras.salvar(self.env, vals, bool(aplicar_pendentes), chave, previa_token)

    # ================================================================== import
    @api.model
    def importar_previa(self, journal_id, nome, arquivo_b64, mapeamento=None):
        """Statement preview (§2.4) — delegated to ``services/importador.py`` (T7)."""
        self._gzc_exigir()
        try:
            conteudo = base64.b64decode(arquivo_b64 or '', validate=False)
        except (binascii.Error, ValueError, TypeError):
            raise UserError(self.env._(
                "The file could not be read. Choose it again.")) from None
        return importador.previa(self.env, int(journal_id), nome, conteudo, mapeamento or None)

    @api.model
    def importar(self, token, forcar_indices=None, chave=None, ignorar_linhas_com_erro=False):
        """Import what the preview showed (§2.4); same token + key → same import."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        return importador.importar(self.env, token, tuple(forcar_indices or ()), chave,
                                   ignorar_linhas_com_erro=bool(ignorar_linhas_com_erro))

    @api.model
    def desfazer_importacao(self, importacao_id, chave):
        """Undo an import without reconciled lines (§2.4)."""
        self._gzc_exigir()
        chave = self._gzc_chave(chave)
        return importador.desfazer(self.env, int(importacao_id), chave)

    # ============================================================ balance/metrics
    @api.model
    def saldo(self, journal_id, data_ate=None):
        """Bank × system balance (§2.4 ``saldo``) — ``services/saldo.py`` (T13)."""
        self._gzc_exigir()
        journal = self.env['account.journal'].browse(int(journal_id)).exists()
        if not journal:
            raise UserError(self.env._("The bank account no longer exists. Reload the screen."))
        company = journal.sudo().company_id
        if not self.env.su and company not in self.env.companies:
            raise AccessError(self.env._(
                "The bank account belongs to %(company)s, which is not selected in the company "
                "switcher. Select it and try again.", company=company.display_name))
        journal = journal.with_company(company)
        data = fields.Date.to_date(data_ate) if data_ate else fields.Date.context_today(self)
        from ..services import saldo as svc_saldo
        return svc_saldo.saldo(journal.env, journal, data)

    @api.model
    def metricas(self, company_ids=None, periodo=None):
        """The 4 quality metrics (§2.4 ``metricas``) — ``services/auditoria.py`` (T13)."""
        self._gzc_exigir()
        companies = self._gzc_companies(company_ids)
        funcao = getattr(auditoria, 'metricas', None)
        if not callable(funcao):
            raise UserError(self.env._(
                "Quality metrics are not available in this version of the module. Ask your "
                "administrator to update gz_conciliacao."))
        return funcao(self.env, companies, periodo or {})

    @api.model
    def painel_info(self, company_ids=None):
        """Screen strips (T12): learning summary and the quality card, read only.

        ``{aprendizado: {n, meses}, qualidade: metricas() of the last 30 days | False}``;
        ``n`` = distinct bank lines that taught a positive pattern in the last 12 months
        (decisao_admin §4.1 "Aprendi com N conciliações dos últimos 12 meses").
        """
        self._gzc_exigir()
        companies = self._gzc_companies(company_ids)
        hoje = fields.Date.context_today(self)
        desde = hoje - timedelta(days=365)
        n = 0
        if companies:
            n = self.env.execute_query(SQL(
                """SELECT COUNT(DISTINCT e.statement_line_id)
                     FROM gzc_padrao_evento e
                     JOIN account_bank_statement_line l ON l.id = e.statement_line_id
                     JOIN account_move m ON m.id = l.move_id
                    WHERE e.company_id = ANY(%s) AND e.tipo = 'positivo' AND m.date >= %s""",
                companies.ids, desde))[0][0]
        funcao = getattr(auditoria, 'metricas', None)
        qualidade = False
        if callable(funcao) and companies:
            qualidade = funcao(self.env, companies, {
                'de': fields.Date.to_string(hoje - timedelta(days=30)),
                'ate': fields.Date.to_string(hoje)})
            qualidade['disjuntor'] = {str(k): v for k, v in (qualidade.get('disjuntor') or {}).items()}
        return {'aprendizado': {'n': n, 'meses': 12}, 'qualidade': qualidade}

    # ================================================================ patterns
    @api.model
    def padroes(self, filtros=None, offset=0, limit=80):
        """Learned patterns of the selected companies (§2.4 ``padroes``)."""
        self._gzc_exigir()
        filtros = dict(filtros or {})
        companies = self._gzc_companies(filtros.get('company_ids'))
        dominio = Domain('company_id', 'in', companies.ids)
        if filtros.get('estado'):
            dominio &= Domain('estado', '=', filtros['estado'])
        else:
            dominio &= Domain('estado', '=', 'ativo')
        if filtros.get('tipo'):
            dominio &= Domain('tipo', '=', filtros['tipo'])
        if filtros.get('busca'):
            dominio &= Domain('chave', 'ilike', filtros['busca']) \
                | Domain('destino_account_id.name', 'ilike', filtros['busca']) \
                | Domain('destino_partner_id.name', 'ilike', filtros['busca'])
        Padrao = self.env['gzc.padrao']
        total = Padrao.search_count(dominio)
        padroes = Padrao.search(dominio, offset=max(int(offset or 0), 0),
                                limit=min(max(int(limit or 80), 1), 200),
                                order='n_pos desc, id')
        return {'padroes': [self._gzc_padrao_dict(p) for p in padroes], 'total': total}

    @api.model
    def _gzc_padrao_dict(self, p):
        conta, parceiro = p.destino_account_id, p.destino_partner_id
        return {
            'id': p.id,
            'empresa': apresentacao.empresa_dict(p.company_id),
            'sentido': p.sentido,
            'tipo': p.tipo,
            'tipo_chave': p.tipo_chave,
            'chave': p.chave,
            'conta': {'id': conta.id, 'nome': conta.name, 'codigo': conta.code} if conta else False,
            'parceiro': {'id': parceiro.id, 'nome': parceiro.name} if parceiro else False,
            'estado': p.estado,
            'n_pos': p.n_pos,
            'n_neg': p.n_neg,
            'predominancia': p.predominancia,
            'ultima_vez': apresentacao.iso(p.ultima_vez),
        }

    @api.model
    def _gzc_padrao(self, padrao_id):
        padrao = self.env['gzc.padrao'].with_context(active_test=False).browse(
            int(padrao_id)).exists()
        if not padrao:
            raise UserError(self.env._("This learned pattern no longer exists. Reload the list."))
        company = padrao.sudo().company_id
        if not self.env.su and company not in self.env.companies:
            raise AccessError(self.env._(
                "The pattern belongs to %(company)s, which is not selected in the company "
                "switcher. Select it and try again.", company=company.display_name))
        return padrao.with_company(company)

    @api.model
    def padrao_esquecer(self, padrao_id, chave):
        """Manager: forget a pattern (revoked + negative event, V8/§2.4)."""
        self._gzc_exigir(GRUPO_GESTOR)
        chave = self._gzc_chave(chave)
        padrao = self._gzc_padrao(padrao_id)
        resultado = aprendizado.esquecer(padrao.env, padrao, chave)
        return {'ok': True, 'repetida': bool(resultado.get('repetida'))}

    @api.model
    def padrao_promover(self, padrao_id):
        """``vals`` for ``regra_previa`` from a classification pattern (§2.4)."""
        self._gzc_exigir()
        padrao = self._gzc_padrao(padrao_id)
        if padrao.tipo != 'classificacao' or not padrao.destino_account_id:
            raise UserError(self.env._(
                "Only patterns that post to an account can become a rule. Partner patterns are "
                "used by the engine to match bills."))
        condicoes = {'sentido': padrao.sentido, 'texto': '', 'documento': '', 'partner_ids': [],
                     'journal_ids': [], 'valor': {'op': False, 'min': False, 'max': False}}
        if padrao.tipo_chave == 'documento':
            condicoes['documento'] = padrao.chave
        elif padrao.tipo_chave == 'parceiro':
            try:
                condicoes['partner_ids'] = [int(padrao.chave)]
            except ValueError:
                condicoes['texto'] = padrao.chave
        else:
            condicoes['texto'] = padrao.chave
        return {
            'nome': self.env._("%(chave)s → %(conta)s", chave=padrao.chave,
                      conta=padrao.destino_account_id.name),
            'condicoes': condicoes,
            'acao': {'linhas': [{
                'account_id': padrao.destino_account_id.id,
                'partner_id': padrao.destino_partner_id.id or False,
                'product_id': padrao.destino_product_id.id or False,
                'amount_type': 'percentage',
                'amount_string': '100',
                'analytic': dict(padrao.destino_analytic or {}),
            }]},
            'destino': 'sugerir',
            'trigger': 'manual',
            'company_ids': [padrao.company_id.id],
            'padrao_id': padrao.id,
        }

    # ============================================================ recalculation
    @api.model
    def recalcular(self, linha_ids=None, journal_id=None):
        """Recalculate suggestions (§2.4 ``recalcular``, deterministic)."""
        self._gzc_exigir()
        if linha_ids:
            linhas, _sumidas = self._gzc_linhas(linha_ids)
            resumo = sugestoes.recalcular(self.env, linhas=linhas)
        elif journal_id:
            journal = self.env['account.journal'].browse(int(journal_id)).exists()
            if not journal:
                raise UserError(self.env._("The bank account no longer exists. Reload the screen."))
            company = journal.sudo().company_id
            if not self.env.su and company not in self.env.companies:
                raise AccessError(self.env._(
                    "The bank account belongs to %(company)s, which is not selected in the "
                    "company switcher. Select it and try again.", company=company.display_name))
            journal = journal.with_company(company)
            resumo = sugestoes.recalcular(journal.env, journal=journal)
        else:
            resumo = sugestoes.recalcular(self.env)
        return {'n': resumo.get('sugestoes', 0), 'linhas': resumo.get('linhas', 0),
                'empresas_lote_grande': list(resumo.get('empresas_lote_grande') or [])}

    @api.model
    def reconstruir_aprendizado(self, company_ids=None):
        """Manager: queue the learning rebuild of the selected companies (V14)."""
        self._gzc_exigir(GRUPO_GESTOR)
        companies = self._gzc_companies(company_ids)
        aprendizado.agendar_reconstrucao(self.env, companies)
        return {'agendadas': companies.ids}
