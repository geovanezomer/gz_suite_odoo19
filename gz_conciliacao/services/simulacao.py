# -*- coding: utf-8 -*-
"""Dry run of a reconciliation decision for ``gzc.api.simular`` (decisao_admin §2.4) — owner: T10.

Uses the applier's own normalisation and planning (``services/aplicador.py``,
T6) so that "simulate" and "apply" can never disagree, but stops before the
booking: nothing is written. The planning runs inside a savepoint that is
always rolled back (it may take row locks on a transfer's other side; the
rollback releases them at once).

The difference block follows §3.6 with the applier's functions: materiality
``aplicador._diferenca_material`` and the policy account
``aplicador._conta_diferenca_padrao``.
"""
from odoo.exceptions import UserError

from ..motor import diferenca as motor_diferenca
from . import aplicador
from . import contas as svc_contas
from .snapshot import centavos
from .apresentacao import rotulo_conta


class _Desfazer(Exception):
    """Internal: forces the rollback of the simulation savepoint."""


def _soma(env, st_line, d):
    """``(extrato, selecionado)`` in absolute currency units, plus the items used."""
    currency = st_line.company_id.currency_id
    extrato = abs(st_line.amount)
    selecionado = 0.0
    amls = env['account.move.line']
    if d['acao'] == 'casar':
        for linha_id in d['linhas_irmas']:
            irma = env['account.bank.statement.line'].browse(linha_id).exists()
            if irma and irma.company_id == st_line.company_id:
                extrato += abs(irma.amount)
        amls = env['account.move.line'].browse(d['aml_ids']).exists()
        amls = amls.filtered(lambda a: a.company_id == st_line.company_id)
        for aml in amls:
            if aml.id in d['valores']:
                selecionado += abs(d['valores'][aml.id])
            else:
                selecionado += abs(aml.amount_residual)
    elif d['acao'] == 'lancar':
        selecionado = sum(abs(r['valor']) for r in d['rateio'])
    else:
        selecionado = extrato
    return currency.round(extrato), currency.round(selecionado), amls


def _rotulos_natureza(env):
    return {
        'tarifa': env._("Bank fees"),
        'juros_pagos': env._("Interest and late fees paid"),
        'juros_recebidos': env._("Interest and late fees received"),
        'desconto_concedido': env._("Discount granted"),
        'desconto_obtido': env._("Discount obtained"),
        'arredondamento': env._("Rounding"),
    }


#: 2611 (owner): which configured difference accounts make sense for each case — the bank line's
#: direction and the sign of ``delta = |bank| − Σ items``. Paid MORE than the bills (late boleto):
#: interest/fees paid or a bank fee; paid LESS: discount obtained. Received MORE: interest
#: received; received LESS: discount granted or a bank fee withheld.
NATUREZAS_POSSIVEIS = {
    ('saida', 1): ('juros_pagos', 'tarifa'),
    ('saida', -1): ('desconto_obtido',),
    ('entrada', 1): ('juros_recebidos',),
    ('entrada', -1): ('desconto_concedido', 'tarifa'),
}


def _opcoes(env, st_line, delta, conta, parceiro):
    """Ways to treat ``delta = |bank| − Σ items`` (2611: named by their nature).

    The account the policy suggests (``aplicador._conta_diferenca_padrao``, the same one the
    write-off books) comes first with ``sugerida=True``; the other configured accounts that fit
    the case follow, so the person sees WHICH account each option books and can pick another
    one without typing it. Each ``rotulo`` says the nature and the account; ``origem`` tells the
    screen where the account comes from (the company's difference accounts in Settings).
    """
    company = st_line.company_id
    cfg = aplicador._config(company)
    rotulos = _rotulos_natureza(env)
    natureza = motor_diferenca.natureza_baixa(centavos(st_line.amount), centavos(delta), cfg)
    if conta and cfg.conta_diferenca(natureza) != conta.id:
        # the policy chose another account (the rounding one, inside the tolerance): name it
        natureza = next((nat for nat, conta_id in cfg.contas_diferenca if conta_id == conta.id),
                        natureza)
    sentido = 'entrada' if st_line.amount > 0 else 'saida'
    possiveis = [natureza] + [n for n in NATUREZAS_POSSIVEIS[(sentido, 1 if delta > 0 else -1)]
                              if n != natureza]
    opcoes, usadas = [], set()
    for nat in possiveis:
        alvo = conta if nat == natureza and conta else env['account.account'].browse(
            cfg.conta_diferenca(nat) or [])
        if not alvo or alvo.id in usadas:
            continue
        usadas.add(alvo.id)
        opcoes.append({'modo': 'baixar', 'account_id': alvo.id, 'natureza': nat,
                       'sugerida': nat == natureza,
                       'rotulo': '%s → %s %s' % (rotulos.get(nat, nat), alvo.code, alvo.name)})
    if delta < 0:
        opcoes.append({'modo': 'parcial', 'account_id': None,
                       'rotulo': env._("Leave open on the item")})
    elif parceiro:
        opcoes.append({'modo': 'adiantamento', 'account_id': None,
                       'rotulo': env._("Keep as an advance of %(parceiro)s",
                                   parceiro=parceiro.display_name)})
    return opcoes


def _specs_casadas(pares):
    """``{(plan index, spec index)}`` of the planned lines the applier will match with an item
    (``_Aplicacao.pares``): they settle a document and are not nature lines."""
    casadas = set()
    for plano_idx, spec_idx, alvo in pares:
        casadas.add((plano_idx, spec_idx))
        if isinstance(alvo, tuple):
            casadas.add(tuple(alvo))
    return casadas


def simular(env, st_line, decisao):
    """``{ok, linhas_lancamento, soma, diferenca, avisos, bloqueios}`` (§2.4).

    ``soma`` and ``diferenca.valor`` are signed like the bank line (the
    screen's ``Extrato − Selecionado = Falta``).
    """
    company = st_line.company_id
    currency = company.currency_id
    d = aplicador._normalizar_decisao(env, decisao)
    if d['acao'] == 'transferir' and d['company_destino_id'] \
            and d['company_destino_id'] != company.id:
        d['acao'] = 'intercompany'
    sinal = -1 if st_line.amount < 0 else 1
    extrato, selecionado, amls = _soma(env, st_line, d)
    falta = currency.round(extrato - selecionado)
    avisos, bloqueios, linhas = [], [], []

    diferenca = {'valor': 0.0, 'material': False, 'conta_sugerida': False, 'opcoes': []}
    if d['acao'] == 'casar' and amls and not currency.is_zero(falta):
        conta = aplicador._conta_diferenca_padrao(company, st_line.amount, falta)
        parceiros = amls.partner_id
        parceiro = (env['res.partner'].browse(d['partner_id']).exists() if d['partner_id']
                    else (parceiros if len(parceiros) == 1 else env['res.partner']))
        diferenca = {
            'valor': sinal * falta,
            'material': aplicador._diferenca_material(company, falta, selecionado),
            'conta_sugerida': conta.id or False,
            'opcoes': _opcoes(env, st_line, falta, conta, parceiro),
        }
        if not conta:
            avisos.append(env._(
                "No difference account is configured for %(company)s: a Manager can set it in "
                "Settings › Accounting › Bank Reconciliation.", company=company.display_name))
        if diferenca['material'] and not aplicador._e_gestor(env):
            avisos.append(env._(
                "The difference is above the company's limit: only a Manager can write it off. "
                "You can leave it open on the item."))

    plano, casadas = [], set()
    try:
        with env.cr.savepoint(flush=False):
            try:
                ap = aplicador._Aplicacao(env, st_line, d, 'simular', 'ui',
                                          st_line.gzc_sugestao_id, None)
                ap.resultado = ap._resultado_vs_sugestao()
                aplicador._exigir_aberta(env, st_line)
                aplicador._exigir_periodo_aberto(env, st_line)
                aplicador._exigir_moeda_empresa(env, st_line)
                if d['acao'] == 'casar':
                    alvos = ap._amls_alvo()
                    ap._planejar_casar(alvos, ap._irmas())
                elif d['acao'] == 'lancar':
                    ap._planejar_lancar()
                elif d['acao'] == 'transferir':
                    alvos, par = ap._alvos_transferencia()
                    ap._planejar_transferencia(alvos, par)
                else:
                    ap._planejar_intercompany()
                plano = [(p['linha'], p['specs'], p['parceiro_liquidez']) for p in ap.planos]
                casadas = _specs_casadas(ap.pares)
                avisos.extend(ap.revisar)
            except UserError as erro:  # AccessError and LockError are UserErrors too
                bloqueios.append(str(erro.args[0] if erro.args else erro))
            raise _Desfazer()
    except _Desfazer:
        pass

    # CONC12: "What will be booked" — every line with account, product and partner, as the
    # applier would write them (the common case already filled: product from the account, the
    # bank as partner of fees/IOF/interest). A nature line still without product or partner is
    # flagged ``falta``: it will go to the Complete queue.
    passagem = None
    for indice_plano, (linha, specs, parceiro_liq) in enumerate(plano):
        liquidez = linha.journal_id.default_account_id
        valor = linha.amount
        parceiro_banco = parceiro_liq or linha.partner_id
        linhas.append({'conta': rotulo_conta(liquidez), 'parceiro': parceiro_banco.name or '',
                       'produto': '', 'debito': max(valor, 0.0), 'credito': max(-valor, 0.0),
                       'rotulo': linha.payment_ref or '', 'natureza': False, 'falta': []})
        if passagem is None:
            passagem = svc_contas.contas_de_passagem(env, company, linha.journal_id)
        for indice_spec, spec in enumerate(specs):
            balance = spec['balance']
            # The same rule as the Complete queue (``contas.linhas_natureza``): a nature account
            # and not matched with an item.
            natureza = svc_contas.conta_de_natureza(spec['conta'], passagem) \
                and (indice_plano, indice_spec) not in casadas
            faltando = [campo for campo, valor in (('produto', spec['produto']),
                                                ('parceiro', spec['parceiro'])) if not valor] \
                if natureza else []
            linhas.append({'conta': rotulo_conta(spec['conta']),
                           'parceiro': spec['parceiro'].name or '',
                           'produto': spec['produto'].display_name or '',
                           'debito': max(balance, 0.0), 'credito': max(-balance, 0.0),
                           'rotulo': spec['nome'] or '', 'natureza': natureza, 'falta': faltando})
            if faltando:
                avisos.append(env._(
                    "%(conta)s will be booked without %(falta)s: the line goes to the Complete "
                    "tab.", conta=rotulo_conta(spec['conta']),
                    falta=' / '.join(env._("product") if f == 'produto' else env._("partner")
                                     for f in faltando)))
    return {
        'ok': not bloqueios,
        'linhas_lancamento': linhas,
        'soma': {'extrato': sinal * extrato, 'selecionado': sinal * selecionado,
                 'falta': sinal * falta},
        'diferenca': diferenca,
        'avisos': avisos,
        'bloqueios': bloqueios,
    }
