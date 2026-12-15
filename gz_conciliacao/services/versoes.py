# -*- coding: utf-8 -*-
"""CONC12 — Correct, Undo to the previous version, Redo and the timeline (delivery 2).

The versions of a bank line's booking are its ``gzc.decisao`` rows — no second history:

* an apply (``aceitou``/``ajustou``/``manual``) is version 1;
* each correction is a new decision ``resultado='corrigida'`` with ``decisao_anterior_id`` (the
  version it replaced) and, in ``rateio_json``, the ``antes``/``depois`` of the nature lines;
* ``gravado_json`` of every version is what it left on the bank entry (:func:`snapshot`);
* an undo is a ``desfeita`` decision pointing to the undone version
  (``decisao_desfeita_id``): undoing a correction goes back to the previous version (the line
  stays reconciled); undoing an apply sends the line back to "To reconcile".

**Correct** changes account, product, partner, analytic and label of the NATURE lines
(``contas.linhas_natureza``) — never amounts, dates or matched items (those are Undo + match
again). Two ways, chosen by :func:`caminho` and announced by the preview:

* ``no_lugar`` — the same entry, the same number, one ``write`` on its lines: when the booking
  was made by this screen, has no tax and the journal is not secured by hash;
* ``ciclo`` — undo + redo inside the same savepoint: the core undo
  (``action_undo_reconciliation``) and the booking rebuilt line by line with the applier's
  own ``_gravar``/``_conciliar``/``_pos_condicao`` (bank moved once, matched items settled
  again with the same residual). Still the same entry and number.

An entry already secured by its hash is never changed (both ways refused).

**Who** (:func:`exigir_autoria`): an Operator corrects/undoes only their own version, made on
the same day OF THE BRANCH (``contexto.hoje_unidade``), not by the automatic job; the rest, and
lines without history in this screen, only a Manager — and then a free text is required on
top of the one-tap reason. Every refusal says who did it and when.
"""
import logging

from markupsafe import Markup, escape

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import formatLang

from . import aplicador, aprendizado, auditoria, contexto, preencher
from . import contas as svc_contas
from .apresentacao import iso, rotulo_conta

_logger = logging.getLogger(__name__)

#: Fields of a nature line that Correct may change.
CAMPOS = ('account_id', 'product_id', 'partner_id', 'analytic_distribution', 'name')
#: Codes of the one-tap reasons (labels in :func:`motivos`).
MOTIVOS = ('conta', 'parceiro', 'titulo', 'duplicado')
#: Redo is offered for a few seconds on screen; the server accepts it this long after the undo.
MINUTOS_REFAZER = 10


# =============================================================================
# Reasons and authorship
# =============================================================================

def motivos(env):
    """The four one-tap reasons (code, label), in this order."""
    return [
        {'codigo': 'conta', 'rotulo': env._("Wrong account or product")},
        {'codigo': 'parceiro', 'rotulo': env._("Wrong partner")},
        {'codigo': 'titulo', 'rotulo': env._("Wrong item matched")},
        {'codigo': 'duplicado', 'rotulo': env._("Posted twice")},
    ]


def texto_motivo(env, motivo, texto=None):
    """``(justification text, has free text)`` from a reason code or a free text + extra text."""
    motivo = (motivo or '').strip()
    texto = (texto or '').strip()
    rotulos = {m['codigo']: m['rotulo'] for m in motivos(env)}
    if motivo in rotulos:
        base, livre = rotulos[motivo], bool(texto)
    else:
        base, livre = motivo, bool(motivo or texto)
    return ' — '.join(p for p in (base, texto) if p), livre


def _quando(env, company, momento):
    """Date and time of ``momento`` (naive UTC) in the branch, ``dd/mm/yyyy hh:mm``."""
    return contexto.agora_unidade(company, momento).strftime('%d/%m/%Y %H:%M')


def propria_do_dia(env, versao):
    """``versao`` was made by this user, today in the branch, not by the automatic job."""
    if not versao or versao.user_id != env.user or versao.canal == 'auto':
        return False
    company = versao.company_id
    return contexto.hoje_unidade(company, versao.create_date) == contexto.hoje_unidade(company)


def exigir_autoria(env, linha, versao, livre, verbo):
    """Operator: own version of today (branch day). Manager: anything, with a free text when it
    is someone else's, of another day, automatic or without history. ``verbo`` is the action
    already translated ("undo", "correct")."""
    if propria_do_dia(env, versao):
        return
    if versao:
        autoria = env._("%(user)s did it on %(when)s", user=versao.user_id.name,
                        when=_quando(env, linha.company_id, versao.create_date))
        if versao.canal == 'auto':
            autoria = env._("the automatic reconciliation did it on %(when)s",
                            when=_quando(env, linha.company_id, versao.create_date))
    else:
        autoria = env._("it was reconciled outside the Reconcile screen, with no history here")
    if not aplicador._e_gestor(env):
        raise AccessError(env._(
            "You can %(verbo)s only what you did yourself today. On this line %(autoria)s: ask "
            "a Manager.", verbo=verbo, autoria=autoria))
    if not livre:
        raise UserError(env._(
            "On this line %(autoria)s. Besides the reason, write in a few words why you %(verbo)s "
            "it.", autoria=autoria, verbo=verbo))


# =============================================================================
# Snapshot of the booking
# =============================================================================

def _linha_dict(aml, natureza):
    conciliada = (aml.matched_debit_ids.debit_move_id | aml.matched_credit_ids.credit_move_id) - aml
    return {
        'aml_id': aml.id,
        'account_id': aml.account_id.id, 'conta': rotulo_conta(aml.account_id),
        'product_id': aml.product_id.id or False, 'produto': aml.product_id.display_name or '',
        'partner_id': aml.partner_id.id or False, 'parceiro': aml.partner_id.display_name or '',
        'analytic_distribution': dict(aml.analytic_distribution or {}),
        'name': aml.name or '',
        'debito': aml.debit, 'credito': aml.credit,
        'natureza': aml in natureza,
        'conciliada_com': conciliada.ids,
        'reconcile_model_id': aml.reconcile_model_id.id or False,
        'tax_ids': aml.tax_ids.ids, 'tax_tag_ids': aml.tax_tag_ids.ids,
        'tax_repartition_line_id': aml.tax_repartition_line_id.id or False,
    }


def snapshot(linha):
    """What the bank entry of ``linha`` carries now: the bank leg's partner and every
    counterpart line (JSON). Stored as ``gzc.decisao.gravado_json``."""
    liquidez, _suspensa, outras = linha._seek_for_lines()
    natureza = svc_contas.linhas_natureza(linha.move_id)
    return {
        'parceiro_liquidez': liquidez[:1].partner_id.id or False,
        'liquidez': {'conta': rotulo_conta(liquidez[:1].account_id),
                     'parceiro': liquidez[:1].partner_id.display_name or '',
                     'debito': sum(liquidez.mapped('debit')),
                     'credito': sum(liquidez.mapped('credit'))},
        'linhas': [_linha_dict(aml, natureza) for aml in outras.sorted('id')],
    }


# =============================================================================
# Versions
# =============================================================================

def versao_vigente(env, linha):
    """The decision whose booking the line carries now (``aplicador._ultima_decisao_efetiva``)."""
    return aplicador._ultima_decisao_efetiva(env, linha)


def e_completar(decisao):
    """``decisao`` is a fill of the Complete queue (not a correction of its own)."""
    return bool(decisao) and decisao.resultado == 'corrigida' \
        and bool((decisao.rateio_json or {}).get('completar'))


def versao_autora(versao):
    """The version that says WHO booked the line and HOW (screen or legacy): ``versao`` itself,
    or — when it is a Complete — the version it completed, going back past every Complete.

    Owner's decision of 15/12 (SEG-1): Complete only fills blanks; it never makes the person
    who completed the author of the line (Correct needs the author of the day or a Manager)
    nor turns a legacy booking into one of this screen (Correct in place)."""
    vistas = set()
    while e_completar(versao) and versao.id not in vistas:
        vistas.add(versao.id)
        versao = versao.decisao_anterior_id
    return versao


def linha_do_tempo(env, linha):
    """Every decision of the line, oldest first, the undone ones flagged (struck on screen)."""
    Decisao = env['gzc.decisao']
    decisoes = Decisao.search([('statement_line_id', '=', linha.id)], order='id')
    desfeitas = set(decisoes.filtered(lambda d: d.resultado == 'desfeita').decisao_desfeita_id.ids)
    vigente = versao_vigente(env, linha)
    rotulos = dict(Decisao._fields['resultado']._description_selection(env))
    canais = dict(Decisao._fields['canal']._description_selection(env))
    saida = []
    for d in decisoes:
        saida.append({
            'id': d.id,
            'resultado': d.resultado,
            'rotulo': rotulos.get(d.resultado, d.resultado),
            'canal': d.canal, 'canal_rotulo': canais.get(d.canal, d.canal),
            'usuario': d.user_id.name or '',
            'quando': iso(d.create_date),
            'quando_txt': _quando(env, linha.company_id, d.create_date),
            'motivo': d.justificativa or '',
            'desfeita': d.id in desfeitas,
            'vigente': d == vigente,
            'anterior_id': d.decisao_anterior_id.id or False,
            'desfez_id': d.decisao_desfeita_id.id or False,
            'gravado': (d.gravado_json or {}).get('linhas') or [],
        })
    return saida


# =============================================================================
# Path: in place or undo + redo
# =============================================================================

def caminho(env, linha, versao):
    """``(codigo, motivos)``: ``no_lugar`` or ``ciclo`` (with why). Refuses a secured entry."""
    move = linha.move_id
    if move.inalterable_hash:
        raise UserError(env._(
            "The entry %(move)s is secured by its inalterability hash and cannot be changed. "
            "Ask the accountant for a reversal entry.", move=move.name))
    porque = []
    if not versao or versao.canal == 'legado':
        porque.append(env._("the entry was not booked by this screen"))
    if move.line_ids.tax_ids or move.line_ids.tax_line_id:
        porque.append(env._("the entry has taxes"))
    if move.journal_id.restrict_mode_hash_table:
        porque.append(env._("the journal is secured by hash"))
    return ('ciclo' if porque else 'no_lugar'), porque


# =============================================================================
# Normalisation of the changes
# =============================================================================

class NadaMudou(UserError):
    """The requested values are the ones the lines already carry (nothing to write)."""


def _normalizar(env, linha, alteracoes, natureza):
    """``{aml: {campo: valor}}`` with only real changes; refuses anything not allowed (the
    applier's validators: ``aplicador.validar_*``). Raises :class:`NadaMudou` when every value
    is already there."""
    if not isinstance(alteracoes, (list, tuple)) or not alteracoes:
        raise UserError(env._("Choose what to correct: account, product, partner, analytic or "
                              "label of a line."))
    company = linha.company_id
    AML = env['account.move.line']
    passagem = svc_contas.contas_de_passagem(env, company, linha.journal_id)
    saida = {}
    for item in alteracoes:
        if not isinstance(item, dict) or set(item) - (set(CAMPOS) | {'aml_id'}):
            raise UserError(env._("Invalid correction request. Reload the line and try again."))
        aml = AML.browse(aplicador._int_ou_none(env, item.get('aml_id'), 'aml_id') or []).exists()
        if not aml or aml not in natureza:
            raise UserError(env._(
                "Only the lines that say what the money was (account, product, partner) can be "
                "corrected here. To change a matched item, an amount or the date, undo the "
                "reconciliation and do it again."))
        # Only a value that CHANGES is validated: what the line already carries stays.
        vals = {}
        conta_id = aplicador._int_ou_none(env, item.get('account_id') or None, 'account_id')
        if conta_id and conta_id != aml.account_id.id:
            conta = aplicador.validar_conta(env, env['account.account'].browse(conta_id), linha,
                                            env._("correction"))
            if not svc_contas.conta_de_natureza(conta, passagem):
                raise UserError(env._(
                    "%(conta)s is a bank, transfer, receivable or payable account: a correction "
                    "cannot move the line there. Undo the reconciliation and match or transfer "
                    "it instead.", conta=conta.display_name))
            vals['account_id'] = conta
        if 'product_id' in item:
            produto_id = aplicador._int_ou_none(env, item['product_id'] or None, 'product_id')
            if (produto_id or False) != (aml.product_id.id or False):
                vals['product_id'] = aplicador.validar_produto(env, company, produto_id)
        if 'partner_id' in item:
            parceiro_id = aplicador._int_ou_none(env, item['partner_id'] or None, 'partner_id')
            if (parceiro_id or False) != (aml.partner_id.id or False):
                vals['partner_id'] = aplicador.validar_parceiro(env, company, parceiro_id)
        if 'analytic_distribution' in item:
            analitico = item['analytic_distribution'] or {}
            if not isinstance(analitico, dict):
                raise UserError(env._("Invalid analytic distribution. Choose the analytic "
                                      "account again."))
            analitico = {str(k): aplicador._float(env, v, 'analytic_distribution')
                         for k, v in analitico.items()}
            if analitico != dict(aml.analytic_distribution or {}):
                aplicador.validar_analitica(env, company, analitico)
                vals['analytic_distribution'] = analitico
        if 'name' in item:
            nome = (item['name'] or '').strip()
            if not nome:
                raise UserError(env._("The label of a line cannot be empty."))
            if nome != (aml.name or ''):
                vals['name'] = nome[:256]
        if vals:
            saida.setdefault(aml, {}).update(vals)
    if not saida:
        raise NadaMudou(env._("Nothing changed: the line already has these values."))
    return saida


def _avisos_produto(env, linha, mudancas):
    """Product × account disagreement: allowed, but goes to the Manager's review (as Apply)."""
    avisos = []
    for aml, vals in mudancas.items():
        aviso = aplicador.aviso_produto_conta(
            env, linha.company_id, vals.get('product_id', aml.product_id),
            vals.get('account_id', aml.account_id), linha.amount < 0)
        if aviso:
            avisos.append(aviso)
    return avisos


#: Fields the core recomputes from account/partner/product on write (Odoo 19
#: ``account.move.line._compute_tax_ids`` depends on ``product_id`` and returns no tax on an
#: ``entry``; ``_compute_analytic_distribution`` on account/partner/product). Written with their
#: current value so that a correction changes only what it shows (CONC12 BUG-2, BUG-9).
PROTEGIDOS = (('tax_ids', ('product_id',)),
              ('analytic_distribution', ('account_id', 'partner_id', 'product_id')))


def _comandos(mudancas):
    comandos = []
    for aml, vals in mudancas.items():
        valores = {}
        for campo, valor in vals.items():
            valores[campo] = valor.id or False if hasattr(valor, '_name') else valor
        for campo, gatilhos in PROTEGIDOS:
            if campo not in valores and any(g in valores for g in gatilhos):
                valores[campo] = [Command.set(aml.tax_ids.ids)] if campo == 'tax_ids' \
                    else dict(aml.analytic_distribution or {})
        comandos.append(Command.update(aml.id, valores))
    return comandos


def _parceiro_liquidez(linha, mudancas, natureza):
    """New partner of the bank leg: follows the nature partner when there is one nature line
    and the bank leg had the same (old) partner; else unchanged (``None``)."""
    if len(natureza) != 1 or natureza not in mudancas or 'partner_id' not in mudancas[natureza]:
        return None
    liquidez = linha._seek_for_lines()[0][:1]
    if liquidez.partner_id == natureza.partner_id:
        return mudancas[natureza]['partner_id']
    return None


# =============================================================================
# Preview and booking of a correction
# =============================================================================

def _depois(snap, mudancas, parceiro_liq):
    """The snapshot ``snap`` with ``mudancas`` applied (for the preview)."""
    por_id = {aml.id: vals for aml, vals in mudancas.items()}
    linhas = []
    for item in snap['linhas']:
        novo = dict(item)
        for campo, valor in por_id.get(item['aml_id'], {}).items():
            if campo == 'account_id':
                novo.update(account_id=valor.id, conta=rotulo_conta(valor))
            elif campo == 'product_id':
                novo.update(product_id=valor.id or False, produto=valor.display_name or '')
            elif campo == 'partner_id':
                novo.update(partner_id=valor.id or False, parceiro=valor.display_name or '')
            else:
                novo[campo] = valor
        novo['mudou'] = item['aml_id'] in por_id
        linhas.append(novo)
    liquidez = dict(snap['liquidez'])
    if parceiro_liq is not None:
        liquidez['parceiro'] = parceiro_liq.display_name or ''
    return {'liquidez': liquidez, 'linhas': linhas}


def previa(env, linha, alteracoes):
    """``{caminho, porque, antes, depois, avisos, bloqueios, exige_texto, motivos}`` — nothing
    is written."""
    bloqueios, avisos = [], []
    snap = snapshot(linha)
    resultado = {'caminho': False, 'porque': [], 'antes': snap, 'depois': snap, 'avisos': avisos,
                 'bloqueios': bloqueios, 'exige_texto': False, 'motivos': motivos(env)}
    try:
        versao, natureza = _pode_corrigir(env, linha)
        autora = versao_autora(versao)
        resultado['exige_texto'] = not propria_do_dia(env, autora)
        if not propria_do_dia(env, autora) and not aplicador._e_gestor(env):
            exigir_autoria(env, linha, autora, True, env._("correct"))
        codigo, porque = caminho(env, linha, autora)
        resultado.update(caminho=codigo, porque=porque)
        mudancas = _normalizar(env, linha, alteracoes, natureza)
        avisos.extend(_avisos_produto(env, linha, mudancas))
        resultado['depois'] = _depois(snap, mudancas, _parceiro_liquidez(linha, mudancas,
                                                                          natureza))
    except UserError as erro:
        bloqueios.append(str(erro.args[0] if erro.args else erro))
    resultado['ok'] = not bloqueios
    return resultado


def _pode_corrigir(env, linha):
    """Checks common to preview and booking; ``(current version, nature lines)``."""
    linha.invalidate_recordset(['is_reconciled'])
    if not linha.is_reconciled:
        raise UserError(env._("This line is not reconciled: there is nothing to correct. "
                              "Reconcile it first."))
    aplicador._exigir_periodo_aberto(env, linha)
    versao = versao_vigente(env, linha)
    if versao and versao.acao in ('transferir', 'intercompany'):
        raise UserError(env._(
            "A transfer has no account, product or partner of its own to correct. Undo it and "
            "transfer again."))
    natureza = svc_contas.linhas_natureza(linha.move_id)
    if not natureza:
        raise UserError(env._(
            "This reconciliation has no line of its own to correct (it only settles documents). "
            "To change what it settled, undo it and match again."))
    return versao, natureza


def corrigir(env, linha, alteracoes, motivo, chave, texto=None, canal='ui'):
    """Correct the nature lines of ``linha`` (see module docstring). Idempotent per key.

    :return: ``{ok, repetida, decisao_id, caminho, mensagem}``.
    """
    aplicador._exigir_grupo(env, aplicador.GRUPO_OPERADOR)
    chave = aplicador.exigir_chave(env, chave)
    linha = aplicador._linha_da_empresa(env, linha)
    env = linha.env
    aplicador._reservar_clique(env, linha, chave)
    feita = aplicador._decisao_da_chave(env, linha, chave)
    if feita:
        return {'ok': True, 'repetida': True, 'decisao_id': feita.id,
                'caminho': (feita.rateio_json or {}).get('caminho') or False,
                'mensagem': env._("This correction was already recorded.")}
    justificativa, livre = texto_motivo(env, motivo, texto)
    if not justificativa:
        raise UserError(env._("Choose the reason of the correction: it is kept in the audit "
                              "trail."))
    with env.cr.savepoint():
        aplicador._travar(env, linha)
        linha.invalidate_recordset()
        versao, natureza = _pode_corrigir(env, linha)
        exigir_autoria(env, linha, versao_autora(versao), livre, env._("correct"))
        decisao = _gravar_versao(env, linha, versao, natureza, alteracoes, justificativa, chave,
                                 canal, resultado='corrigida')
    return {'ok': True, 'repetida': False, 'decisao_id': decisao.id,
            'caminho': decisao.rateio_json.get('caminho'),
            'mensagem': env._("Corrected.")}


def _gravar_versao(env, linha, versao, natureza, alteracoes, justificativa, chave, canal,
                   resultado, desfeita=None, parceiro_liq=None, lote=None, completar=False):
    """Book ``alteracoes`` on the nature lines and record the decision (correction or undo of a
    correction). Runs inside the caller's savepoint. ``parceiro_liq``: the bank leg's partner
    to restore (undo); by default it follows the nature partner (:func:`_parceiro_liquidez`).

    ``completar``: this is the Redo or the Undo of a Complete (:func:`completar`). Like the
    Complete itself it writes in place only and never touches the bank leg's partner (unless
    ``parceiro_liq`` restores it); the Redo keeps the ``completar`` mark, so whoever completed
    never becomes the author of the line (owner's decision of 15/12; CONC12 N1, N2)."""
    mudancas = _normalizar(env, linha, alteracoes, natureza)
    avisos = _avisos_produto(env, linha, mudancas)
    codigo, porque = caminho(env, linha, versao_autora(versao))
    if completar:
        codigo, porque = 'no_lugar', []
    antes = snapshot(linha)
    if parceiro_liq is None and not completar:
        parceiro_liq = _parceiro_liquidez(linha, mudancas, natureza)
    elif parceiro_liq == linha._seek_for_lines()[0][:1].partner_id:
        parceiro_liq = None   # already there
    if codigo == 'no_lugar':
        comandos = _comandos(mudancas)
        if parceiro_liq is not None:
            liquidez = linha._seek_for_lines()[0][:1]
            comandos.append(Command.update(liquidez.id, {'partner_id': parceiro_liq.id or False}))
        estado = linha.move_id.state
        linha.move_id.with_context(skip_readonly_check=True).write({'line_ids': comandos})
        if linha.move_id.state != estado:
            raise UserError(env._("The journal entry changed state unexpectedly, so nothing was "
                                  "saved. Reload the line and try again."))
    else:
        _refazer_ciclo(env, linha, antes, mudancas, parceiro_liq)
    depois = snapshot(linha)
    decisao = auditoria.registrar_decisao(
        env,
        statement_line_id=linha.id,
        company_id=linha.company_id.id,
        journal_id=linha.journal_id.id,
        acao=versao.acao if versao else 'nenhuma',
        aml_ids=[Command.set(versao.aml_ids.ids if versao else [])],
        rateio_json={'caminho': codigo, 'porque': porque,
                     'antes': antes['linhas'], 'depois': depois['linhas'],
                     'parceiro_liquidez_antes': antes['parceiro_liquidez'],
                     'parceiro_liquidez_depois': depois['parceiro_liquidez'],
                     **({'completar': True} if completar and resultado == 'corrigida' else {})},
        valor=linha.amount,
        move_ids=[Command.set([linha.move_id.id])],
        resultado=resultado,
        canal=canal,
        chave=chave,
        decisao_anterior_id=versao.id if versao and resultado == 'corrigida' else False,
        decisao_desfeita_id=desfeita.id if desfeita else False,
        justificativa=justificativa,
        gravado_json=depois,
        revisar=bool(avisos),
        motivo_revisar=' '.join(avisos) or False,
        lote_id=lote.id if lote else False,
    )
    # Learning: the old booking was wrong (negative), the new one is right (positive) — only
    # when what is learned changed (account, product, partner); a label or analytic fix does
    # not make the pattern wrong (CONC12 BUG-12).
    if any(set(vals) & {'account_id', 'product_id', 'partner_id'} for vals in mudancas.values()):
        aprendizado.registrar(env, decisao, 'desfez')
        aprendizado.registrar(env, decisao, 'aplicou')
    _nota_chatter(env, linha, antes, depois, justificativa, codigo, resultado)
    aplicador._liberar_reservas(env, [linha], env['account.move.line'])
    return decisao


def _refazer_ciclo(env, linha, antes, mudancas, parceiro_liq):
    """Undo + redo in the caller's savepoint: core undo, then every counterpart rebuilt (with
    the changes) and matched again with the same items. Bank moved once; same entry/number."""
    por_id = {aml.id: vals for aml, vals in mudancas.items()}
    AML = env['account.move.line']
    alvos = AML.browse(sorted({i for item in antes['linhas'] for i in item['conciliada_com']}))
    residuos = {aml.id: aml.amount_residual for aml in alvos}
    banco_antes = sum(linha._seek_for_lines()[0].mapped('balance'))
    linha.action_undo_reconciliation()
    linha.invalidate_recordset()
    alvos.invalidate_recordset(['amount_residual', 'reconciled'])
    liquidez = linha._seek_for_lines()[0]
    if len(liquidez) != 1 or linha.company_id.currency_id.compare_amounts(
            liquidez.balance, banco_antes) != 0:
        raise UserError(env._("The bank leg changed unexpectedly, so nothing was saved."))

    ap = aplicador._Aplicacao(env, linha, {}, 'corrigir', 'ui', env['gzc.sugestao'], None)
    specs = []
    for indice, item in enumerate(antes['linhas']):
        vals = por_id.get(item['aml_id'], {})
        conta = vals.get('account_id') or env['account.account'].browse(item['account_id'])
        produto = vals['product_id'] if 'product_id' in vals \
            else env['product.product'].browse(item['product_id'] or [])
        parceiro = vals['partner_id'] if 'partner_id' in vals \
            else env['res.partner'].browse(item['partner_id'] or [])
        spec = ap._spec(conta, item['debito'] - item['credito'], parceiro=parceiro,
                        nome=vals.get('name', item['name']),
                        analitico=vals.get('analytic_distribution', item['analytic_distribution']),
                        produto=produto,
                        regra=env['account.reconcile.model'].browse(
                            item['reconcile_model_id'] or []))
        spec['extra'] = {'tax_ids': [Command.set(item['tax_ids'])],
                         'tax_tag_ids': [Command.set(item['tax_tag_ids'])],
                         'tax_repartition_line_id': item['tax_repartition_line_id']}
        specs.append(spec)
        for alvo_id in item['conciliada_com']:
            ap.pares.append((0, indice, AML.browse(alvo_id)))
    for aml_id, residuo in residuos.items():
        ap.esperado[aml_id] = residuo   # settled again exactly as before
    parceiro = parceiro_liq if parceiro_liq is not None \
        else env['res.partner'].browse(antes['parceiro_liquidez'] or [])
    ap._adicionar_plano(linha, specs, parceiro)
    gravadas = [ap._gravar(plano) for plano in ap.planos]
    ap._conciliar(gravadas)
    ap._pos_condicao(gravadas)


def _nota_chatter(env, linha, antes, depois, justificativa, codigo, resultado):
    """The "correction" note on the entry's chatter: before → after of every changed field."""
    rotulos = {'conta': env._("Account"), 'produto': env._("Product"),
               'parceiro': env._("Partner"), 'analytic_distribution': env._("Analytic"),
               'name': env._("Label")}
    depois_por_ordem = depois['linhas']
    itens = []
    for velho, novo in zip(antes['linhas'], depois_por_ordem):
        for chave, rotulo in rotulos.items():
            a, b = velho.get(chave), novo.get(chave)
            if a != b:
                itens.append(Markup('<li>%s — %s: %s → %s</li>') % (
                    velho.get('conta') or '', rotulo, _txt(a), _txt(b)))
    if antes.get('liquidez', {}).get('parceiro') != depois.get('liquidez', {}).get('parceiro'):
        itens.append(Markup('<li>%s — %s: %s → %s</li>') % (
            env._("Bank"), rotulos['parceiro'], _txt(antes['liquidez']['parceiro']),
            _txt(depois['liquidez']['parceiro'])))
    if resultado == 'corrigida':
        titulo = env._("Correction by %(user)s: %(motivo)s", user=env.user.name,
                       motivo=justificativa)
    else:
        titulo = env._("Correction undone by %(user)s (back to the previous version): "
                       "%(motivo)s", user=env.user.name, motivo=justificativa)

    caminho_txt = env._("Same entry, changed in place.") if codigo == 'no_lugar' else \
        env._("Same entry, undone and booked again.")
    linha.move_id.message_post(
        body=Markup('<p>%s</p><ul>%s</ul><p>%s</p>') % (
            titulo, Markup('').join(itens), caminho_txt),
        message_type='comment', subtype_xmlid='mail.mt_note')


def _txt(valor):
    if valor in (None, False, '', {}):
        return '—'
    if isinstance(valor, dict):
        return ', '.join('%s: %s%%' % (k, v) for k, v in valor.items())
    return escape(str(valor))


# =============================================================================
# Undo of a correction and Redo
# =============================================================================

def _alteracoes_para(linha, alvo_linhas):
    """Changes that bring the current nature lines to ``alvo_linhas`` (a stored list of line
    dicts), matched by order among the nature lines of both."""
    natureza = svc_contas.linhas_natureza(linha.move_id).sorted('id')
    alvo = [item for item in alvo_linhas if item.get('natureza')]
    if len(alvo) != len(natureza):
        raise UserError(linha.env._(
            "The entry no longer has the same lines as that version, so it cannot be restored "
            "automatically. Correct it by hand or undo the reconciliation."))
    alteracoes = []
    for aml, item in zip(natureza, alvo):
        alteracoes.append({'aml_id': aml.id, 'account_id': item['account_id'],
                           'product_id': item['product_id'] or False,
                           'partner_id': item['partner_id'] or False,
                           'analytic_distribution': item.get('analytic_distribution') or {},
                           'name': item.get('name') or aml.name})
    return alteracoes


def _nao_restaura(env, erro):
    """The refusal of an undo whose previous version can no longer be written."""
    return UserError(env._(
        "The previous version cannot be restored: %(erro)s Correct the line by hand or undo "
        "the reconciliation.", erro=str(erro.args[0] if erro.args else erro)))


def _parceiro_liquidez_antes(env, linha, correcao):
    """Partner the bank leg had before ``correcao`` (restored as it was, never recalculated —
    CONC12 BUG-7); ``None`` to leave it as it is (a Complete never touches the bank leg)."""
    rateio = correcao.rateio_json or {}
    if 'parceiro_liquidez_antes' not in rateio:
        # Complete recorded before 19.0.1.2.0: it never touched the bank leg — keep it.
        return linha._seek_for_lines()[0][:1].partner_id if rateio.get('completar') else None
    try:
        return aplicador.validar_parceiro(env, linha.company_id,
                                          rateio['parceiro_liquidez_antes'] or False)
    except UserError as erro:
        raise _nao_restaura(env, erro) from None


def voltar_versao(env, linha, correcao, justificativa, chave, canal, lote=None):
    """Undo a correction: the line goes back to the version before it (still reconciled).

    When that version can no longer be written (partner merged or deleted, account archived
    or of another company...), the undo is REFUSED with the reason (CONC12 BUG-3): the trail
    never says "back to the previous version" while the entry stays as it is."""
    versao, natureza = _pode_corrigir(env, linha)
    alvo = (correcao.rateio_json or {}).get('antes') or []
    alteracoes = _alteracoes_para(linha, alvo)
    parceiro_liq = _parceiro_liquidez_antes(env, linha, correcao)
    try:
        _normalizar(env, linha, alteracoes, natureza)
        difere = True
    except NadaMudou:
        difere = False   # the lines already are as before (changed back by hand)
    except UserError as erro:
        raise _nao_restaura(env, erro) from None
    if difere:
        return _gravar_versao(env, linha, versao, natureza, alteracoes, justificativa, chave,
                              canal, resultado='desfeita', desfeita=correcao,
                              parceiro_liq=parceiro_liq, lote=lote,
                              completar=e_completar(correcao))
    return auditoria.registrar_decisao(
        env, statement_line_id=linha.id, company_id=linha.company_id.id,
        journal_id=linha.journal_id.id, acao=correcao.acao,
        valor=linha.amount, move_ids=[Command.set([linha.move_id.id])],
        resultado='desfeita', canal=canal, chave=chave, decisao_desfeita_id=correcao.id,
        justificativa=justificativa, gravado_json=snapshot(linha),
        lote_id=lote.id if lote else False)


def refazer(env, desfazimento, chave):
    """Redo what ``desfazimento`` (a ``desfeita`` decision) undid, right after it."""
    aplicador._exigir_grupo(env, aplicador.GRUPO_OPERADOR)
    desfazimento = desfazimento.exists()
    if not desfazimento or desfazimento.resultado != 'desfeita' \
            or not desfazimento.decisao_desfeita_id:
        raise UserError(env._("There is nothing to redo. Reload the line."))
    linha = desfazimento.statement_line_id
    if not linha:
        raise UserError(env._("The bank line no longer exists. Reload the queue."))
    linha = aplicador._linha_da_empresa(env, linha)
    env = linha.env
    if aplicador._decisao_da_chave(env, linha, chave):
        return {'ok': True, 'repetida': True, 'mensagem': env._("Already redone.")}
    ultima = env['gzc.decisao'].search([('statement_line_id', '=', linha.id)], order='id desc',
                                       limit=1)
    limite = fields.Datetime.now() - _minutos(MINUTOS_REFAZER)
    if ultima != desfazimento or desfazimento.user_id != env.user \
            or desfazimento.create_date < limite:
        raise UserError(env._(
            "Redo works only right after your own undo. Reconcile or correct the line again "
            "instead."))
    original = desfazimento.decisao_desfeita_id
    if original.resultado == 'corrigida':
        alvo = (original.rateio_json or {}).get('depois') or []
        with env.cr.savepoint():
            versao, natureza = _pode_corrigir(env, linha)
            decisao = _gravar_versao(env, linha, versao, natureza, _alteracoes_para(linha, alvo),
                                     env._("Redo: %(motivo)s", motivo=original.justificativa or
                                           ''), chave, 'ui', resultado='corrigida',
                                     completar=e_completar(original))
        return {'ok': True, 'repetida': False, 'decisao_id': decisao.id,
                'mensagem': env._("Redone.")}
    resultado = aplicador.aplicar(env, linha, decisao_de(original), chave, canal='ui',
                                  sugestao=env['gzc.sugestao'])
    resultado['mensagem'] = env._("Redone.")
    return resultado


def decisao_de(decisao):
    """The ``aplicar`` request that books again what ``decisao`` (an apply) booked."""
    r = decisao.rateio_json or {}
    gravado = decisao.gravado_json or {}
    d = {k: r[k] for k in ('acao', 'aml_ids', 'valores', 'linhas_irmas', 'rateio',
                           'journal_destino_id', 'company_destino_id', 'linha_par_id') if r.get(k)}
    d['acao'] = r.get('acao') or decisao.acao
    if r.get('modo') or decisao.diferenca_account_id:
        d['diferenca'] = {'modo': r.get('modo'), 'account_id': decisao.diferenca_account_id.id
                          or None}
    if gravado.get('parceiro_liquidez'):
        d['partner_id'] = gravado['parceiro_liquidez']
    if decisao.justificativa:
        d['justificativa'] = decisao.justificativa
    return d


def _minutos(n):
    from datetime import timedelta
    return timedelta(minutes=n)


# =============================================================================
# Complete queue (delivery 1)
# =============================================================================

def completar(env, linha, chave, product_id=None, partner_id=None):
    """Fill the BLANK product/partner of the nature lines of ``linha`` (never overwrite).

    Without ``product_id``/``partner_id``, the common case (``services/preencher.py``). A
    product whose account is not the line's account is not forced (golden rule 2): that line
    is skipped and the reason returned. Recorded as a correction (version), in place only.
    """
    linha = aplicador._linha_da_empresa(env, linha)
    env = linha.env
    company = linha.company_id
    natureza = svc_contas.linhas_natureza(linha.move_id)
    if linha.move_id.inalterable_hash:
        raise UserError(env._("The entry %(move)s is secured by its inalterability hash and "
                              "cannot be changed.", move=linha.move_id.name))
    produto = env['product.product'].browse(product_id or []).exists()
    parceiro = env['res.partner'].browse(partner_id or []).exists()
    encargos = preencher.contas_encargo(company)
    saida = linha.amount < 0
    alteracoes, pulos = [], []
    for aml in natureza:
        item = {}
        if not aml.product_id:
            novo = produto or preencher.produto(aml.account_id, company, saida)
            da_produto = svc_contas.conta_do_produto(novo, company, saida) if novo else False
            if novo and da_produto and da_produto != aml.account_id:
                pulos.append(env._(
                    "%(produto)s posts to %(esperada)s, the line is on %(conta)s: correct the "
                    "account first.", produto=novo.display_name,
                    esperada=da_produto.with_company(company).display_name,
                    conta=aml.account_id.with_company(company).display_name))
            elif novo:
                item['product_id'] = novo.id
        if not aml.partner_id:
            novo = parceiro or preencher.parceiro(aml.account_id, linha.journal_id, encargos)
            if novo:
                item['partner_id'] = novo.id
        if item:
            alteracoes.append(dict(item, aml_id=aml.id))
    if not alteracoes:
        return {'ok': False, 'motivo': ' '.join(pulos) or env._(
            "Nothing to fill automatically: choose the product and/or the partner.")}
    with env.cr.savepoint():
        aplicador._travar(env, linha)
        aplicador._exigir_periodo_aberto(env, linha)
        versao = versao_vigente(env, linha)
        mudancas = _normalizar(env, linha, alteracoes, natureza)
        antes = snapshot(linha)
        linha.move_id.with_context(skip_readonly_check=True).write(
            {'line_ids': _comandos(mudancas)})
        depois = snapshot(linha)
        justificativa = env._("Completed product/partner (Complete queue).")
        decisao = auditoria.registrar_decisao(
            env, statement_line_id=linha.id, company_id=company.id,
            journal_id=linha.journal_id.id, acao=versao.acao if versao else 'nenhuma',
            aml_ids=[Command.set(versao.aml_ids.ids if versao else [])],
            rateio_json={'caminho': 'no_lugar', 'porque': [], 'antes': antes['linhas'],
                         'depois': depois['linhas'], 'completar': True,
                         'parceiro_liquidez_antes': antes['parceiro_liquidez'],
                         'parceiro_liquidez_depois': depois['parceiro_liquidez']},
            valor=linha.amount, move_ids=[Command.set([linha.move_id.id])],
            resultado='corrigida', canal='ui', chave=chave,
            decisao_anterior_id=versao.id or False, justificativa=justificativa,
            gravado_json=depois)
        aprendizado.registrar(env, decisao, 'aplicou')
        _nota_chatter(env, linha, antes, depois, justificativa, 'no_lugar', 'corrigida')
    return {'ok': True, 'decisao_id': decisao.id, 'avisos': pulos}


def dispensar(env, linha, motivo, chave):
    """Dismiss ``linha`` from the Complete queue with a reason (owner's decision 15/12): e.g.
    999999 or investment income without an identifiable partner. Manager only; nothing is
    booked. Recorded in the trail (``gzc.decisao`` ``dispensada``) and on the entry's chatter;
    the line leaves the queue and the month-end count until its reconciliation is undone."""
    aplicador._exigir_grupo(env, aplicador.GRUPO_GESTOR)
    chave = aplicador.exigir_chave(env, chave)
    linha = aplicador._linha_da_empresa(env, linha)
    env = linha.env
    motivo = (motivo or '').strip()
    if not motivo:
        raise UserError(env._("Write why this line stays without product or partner: the "
                              "reason is kept in the audit trail."))
    if aplicador._decisao_da_chave(env, linha, chave):
        return {'ok': True, 'repetida': True}
    linha.invalidate_recordset(['is_reconciled'])
    if not linha.is_reconciled:
        raise UserError(env._("This line is not reconciled: it is not in the Complete queue."))
    aplicador._travar(env, linha)
    versao = versao_vigente(env, linha)
    decisao = auditoria.registrar_decisao(
        env, statement_line_id=linha.id, company_id=linha.company_id.id,
        journal_id=linha.journal_id.id, acao=versao.acao if versao else 'nenhuma',
        valor=linha.amount, move_ids=[Command.set([linha.move_id.id])],
        resultado='dispensada', canal='ui', chave=chave, justificativa=motivo,
        gravado_json=snapshot(linha))
    linha.gzc_completar_dispensa = motivo[:256]
    linha.move_id.message_post(
        body=env._("Dismissed from the Complete queue by %(user)s: %(motivo)s",
                   user=env.user.name, motivo=motivo),
        message_type='comment', subtype_xmlid='mail.mt_note')
    return {'ok': True, 'repetida': False, 'decisao_id': decisao.id}


def _titulo_fechamento(env):
    return env._("Reconciled bank lines without product or partner")


def verificacao_fechamento_falhou(env, company):
    """The month-end item when the check itself failed (owner's decision 15/12: FAIL-CLOSED
    when the company enabled the policy — the month does not close on an unchecked queue)."""
    return {
        'codigo': 'conciliacao_completar',
        'titulo': _titulo_fechamento(env),
        'quantidade': 1,   # one open item: the check itself (the checklist counts quantity > 0)
        'bloqueante': bool(company.gzc_completar_para_fechar),
        'detalhe': env._(
            "The Complete queue of the bank reconciliation could not be checked (see the server "
            "log). With the policy 'close the month only with the Complete queue empty' "
            "enabled, the month stays open until the check runs: try again or ask the "
            "administrator to look at the log."),
        'action': False,
    }


def verificacao_fechamento(env, company, inicio, fim):
    """Item of the month-end checklist (``gz_fechamento``, through the bridge
    ``gz_conciliacao_fechamento``): reconciled lines of the month still in the Complete queue.
    Blocking only when the company enabled ``gzc_completar_para_fechar``."""
    AML = env['account.move.line']
    dominio = svc_contas.dominio_natureza_incompleta(env, company) + [
        ('date', '>=', inicio), ('date', '<=', fim)]
    linhas = AML.search(dominio).statement_line_id
    titulo = _titulo_fechamento(env)
    detalhe = env._(
        "Postings of the bank statement whose nature line lacks the catalogue product or the "
        "partner (Complete tab of the Reconcile screen). The management report by product and "
        "the partner statements miss them until they are completed.")
    nome_acao = env._("Complete")
    acao = False
    if linhas:
        acao = {'type': 'ir.actions.act_window', 'name': nome_acao,
                'res_model': 'account.bank.statement.line', 'view_mode': 'list,form',
                'target': 'current', 'domain': [('id', 'in', linhas.ids)]}
    return {
        'codigo': 'conciliacao_completar',
        'titulo': titulo,
        'quantidade': len(linhas),
        'bloqueante': bool(company.gzc_completar_para_fechar),
        'detalhe': detalhe,
        'action': acao,
    }
