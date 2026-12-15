# -*- coding: utf-8 -*-
"""Scenarios of the MCP reconciliation tools, shared by the fixture capture and the tests.

The SAME sequence of tool calls runs in two worlds:

* ``antigo`` — a database WITHOUT this bridge (old ``gz_mcp`` methods), driven by
  ``tools/capturar_fixtures.py`` through ``odoo shell``: the *shape* (keys) of each
  answer is written to ``tests/fixtures/<tool>.json``;
* ``novo`` — this module installed: ``test_contrato_mcp.py`` replays the scenarios
  and checks that every old key is still in the answer.

Only the setup of an import to undo differs between worlds (``gz.extrato.importado``
of ``gz_financeiro_br`` × ``gzc.importacao`` of ``gz_conciliacao``).
"""
import base64

from odoo import Command, fields
from odoo.tests import new_test_user
from odoo.tools.misc import file_path

OFX = 'gz_conciliacao/tests/arquivos/bb_generico_sgml.ofx'
MODELOS_LIBERADOS = (
    'account.bank.statement.line', 'account.move', 'account.move.line', 'account.account',
    'account.journal', 'res.partner', 'account.reconcile.model', 'ir.attachment',
    'gz.extrato.importado', 'gzc.importacao', 'gz.conciliacao.memoria', 'gz.conta.memoria',
    'gz.conciliacao.decisao', 'product.product',
)


def _ofx_base64():
    with open(file_path(OFX), 'rb') as arquivo:
        return base64.b64encode(arquivo.read()).decode()


def _liberar(env, model_name):
    if model_name not in env:
        return
    model_id = env['ir.model']._get_id(model_name)
    vals = {'allow_read': True, 'allow_create': True, 'allow_update': True, 'allow_unlink': True}
    regra = env['ai.tool.access'].with_context(active_test=False).search(
        [('model_id', '=', model_id)], limit=1)
    if regra:
        regra.write(dict(vals, active=True))
    else:
        env['ai.tool.access'].create(dict(vals, model_id=model_id))


def preparar(env):
    """Company data, an MCP user and the tool records. Returns the context dict."""
    for modelo in MODELOS_LIBERADOS:
        _liberar(env, modelo)
    company = env.company
    grupos = ['base.group_user', 'account.group_account_manager']
    if env.ref('gz_conciliacao.group_gzc_gestor', raise_if_not_found=False):
        grupos.append('gz_conciliacao.group_gzc_gestor')
    user = new_test_user(env, login='gzc_t16_mcp', groups=','.join(grupos),
                         company_id=company.id, company_ids=[Command.set(company.ids)])
    if 'gz_alcada_maxima' in user._fields:
        user.gz_alcada_maxima = 0
    Journal = env['account.journal']
    diario = Journal.search([('type', '=', 'bank'), ('company_id', '=', company.id)], limit=1)
    diario2 = Journal.create({'name': 'GZC T16 Bank 2', 'code': 'T16B', 'type': 'bank',
                              'company_id': company.id})
    Conta = env['account.account']
    receita = Conta.search([('account_type', '=', 'income'),
                            ('company_ids', 'in', company.ids)], limit=1)
    despesa = Conta.search([('account_type', '=', 'expense'),
                            ('company_ids', 'in', company.ids)], limit=1)
    parceiro = env['res.partner'].create({'name': 'Truxton Clinica Ltda', 'vat': '11222333000181'})
    return {'env': env, 'company': company, 'user': user, 'diario': diario, 'diario2': diario2,
            'receita': receita, 'despesa': despesa, 'parceiro': parceiro}


def _fatura(ctx, valor):
    env = ctx['env']
    fatura = env['account.move'].create({
        'move_type': 'out_invoice', 'partner_id': ctx['parceiro'].id,
        'invoice_date': fields.Date.context_today(env['account.move']),
        'invoice_line_ids': [Command.create({
            'name': 'Servico odontologico', 'quantity': 1, 'price_unit': valor,
            'account_id': ctx['receita'].id, 'tax_ids': [Command.clear()]})],
    })
    fatura.action_post()
    return fatura, fatura.line_ids.filtered(
        lambda l: l.account_id.account_type == 'asset_receivable')


def _linha(ctx, valor, texto, diario=None):
    env = ctx['env']
    return env['account.bank.statement.line'].create({
        'journal_id': (diario or ctx['diario']).id,
        'date': fields.Date.context_today(env['account.move']),
        'payment_ref': texto, 'amount': valor,
    })


def _importacao_antiga(ctx):
    """``gz.extrato.importado`` with one pending line (old world)."""
    env = ctx['env']
    if 'gz.extrato.importado' not in env:
        return False
    imp = env['gz.extrato.importado'].create({
        'nome_arquivo': 'antigo.ofx', 'journal_id': ctx['diario'].id,
        'company_id': ctx['company'].id})
    linha = _linha(ctx, -12.34, 'LINHA DE IMPORTACAO ANTIGA')
    linha.gz_importacao_id = imp.id
    return imp.id


def _importacao_nova(ctx, resultados):
    """``gzc.importacao`` created by ``ofx_importar`` (new world)."""
    saida = resultados.get('ofx_importar', {}).get('importar') or {}
    return saida.get('importacao_id') or False


def rodar(ctx, mundo, chamar):
    """Run every scenario; ``chamar(nome, params)`` executes one tool and returns its answer
    (or raises). Returns ``{tool: {cenario: answer or {'__erro__': message}}}``."""
    resultados = {}

    def passo(nome, cenario, params):
        try:
            saida = chamar(nome, params)
        except Exception as erro:  # noqa: BLE001 — recorded, compared by the caller
            saida = {'__erro__': '%s: %s' % (type(erro).__name__, erro)}
        resultados.setdefault(nome, {})[cenario] = saida
        return saida

    ofx = _ofx_base64()
    d1, d2 = ctx['diario'], ctx['diario2']
    passo('ofx_analisar', 'analisar', {'ofx_base64': ofx, 'journal_id': d1.id})
    passo('ofx_importar', 'importar', {'ofx_base64': ofx, 'journal_id': d1.id})
    imp_id = _importacao_antiga(ctx) if mundo == 'antigo' else _importacao_nova(ctx, resultados)
    passo('extratos_importados', 'listar', {})
    plano = passo('importacao_desfazer', 'plano', {'importacao_id': imp_id})
    if plano.get('token'):
        passo('importacao_desfazer', 'aplicar', {'token': plano['token']})

    fatura, aml = _fatura(ctx, 1500.0)
    l1 = _linha(ctx, 1500.0, 'PIX RECEBIDO TRUXTON CLINICA %s' % fatura.name)
    l2 = _linha(ctx, -35.90, 'TARIFA PACOTE SERVICOS 09/2026')
    l3 = _linha(ctx, -2.90, 'TARIFA PIX ENVIADO')
    l4 = _linha(ctx, -2.90, 'TARIFA PIX ENVIADO')
    l5 = _linha(ctx, -500.0, 'TRANSF ENTRE CONTAS PROPRIAS')
    l6 = _linha(ctx, -120.0, 'COMPRA MATERIAL ESCRITORIO')
    l7 = _linha(ctx, -80.0, 'DEBITO NAO IDENTIFICADO')
    fatura2, aml2 = _fatura(ctx, 777.0)
    l8 = _linha(ctx, 777.0, 'DEPOSITO EM DINHEIRO')
    desp = ctx['despesa']

    passo('sugestoes_recalcular', 'todas', {})
    passo('fila_conciliacao', 'todas', {})
    passo('fila_conciliacao', 'verde', {'faixa': 'verde'})
    passo('conciliar_sugerir', 'linha', {'statement_line_id': l1.id})
    passo('conciliar_aplicar', 'titulo', {'statement_line_id': l8.id, 'move_line_id': aml2.id})
    plano = passo('desconciliar_linhas', 'plano', {'move_line_ids': aml2.ids})
    if plano.get('token'):
        passo('desconciliar_linhas', 'aplicar', {'token': plano['token']})
    plano = passo('aceitar_verdes', 'plano', {})
    if plano.get('token'):
        passo('aceitar_verdes', 'aplicar', {'token': plano['token']})
    passo('extrato_lancar', 'sem_conta', {'statement_line_id': l2.id})
    plano = passo('extrato_lancar', 'plano', {'statement_line_id': l2.id, 'conta': desp.code})
    if plano.get('token'):
        passo('extrato_lancar', 'aplicar', {'token': plano['token']})
    plano = passo('extrato_lancar_lote', 'plano', {'ids': [l3.id, l4.id], 'conta': desp.code})
    if plano.get('token'):
        passo('extrato_lancar_lote', 'aplicar', {'token': plano['token']})
    itens = [{'statement_line_id': l6.id, 'account_id': desp.id}]
    plano = passo('classificar_massa', 'plano', {'linhas': itens})
    if plano.get('token'):
        passo('classificar_massa', 'aplicar', {'linhas': itens, 'token': plano['token']})
    plano = passo('extrato_transferir', 'plano', {'statement_line_id': l5.id,
                                                  'journal_destino_id': d2.id})
    if plano.get('token'):
        passo('extrato_transferir', 'aplicar', {'token': plano['token']})
    passo('extrato_adiar', 'adiar', {'statement_line_id': l7.id, 'motivo': 'Perguntar ao socio'})
    plano = passo('extrato_virar_regra', 'plano', {
        'padrao': 'TARIFA PACOTE SERVICOS', 'conta': desp.code, 'journal_id': d1.id})
    if plano.get('token'):
        passo('extrato_virar_regra', 'aplicar', {'token': plano['token']})
    passo('conciliacao_desempenho', 'padrao', {})
    passo('auto_match_rate', 'padrao', {})
    passo('conciliacao_memoria', 'consultar', {'somente_confiaveis': False})
    passo('conciliacao_memoria', 'aprender', {'acao': 'aprender', 'meses': 1})
    passo('conciliacao_revisar', 'revisar', {'arquivo_base64': ofx, 'journal_id': d1.id})
    return resultados


def chamador(ctx):
    """``chamar(nome, params)`` running the ``ai.tool`` record as the MCP user."""
    env = ctx['env']
    Tool = env['ai.tool'].with_context(active_test=False)

    def chamar(nome, params):
        tool = Tool.search([('name', '=', nome)], limit=1)
        if not tool:
            raise LookupError('ai.tool %s not found' % nome)
        params = dict(params, company_id=ctx['company'].id) if 'token' not in params \
            else dict(params)
        with env.cr.savepoint():
            return tool.with_context(mcp_user_id=ctx['user'].id).execute(params)
    return chamar


def forma(saida):
    """Shape of an answer: top keys + keys of nested dicts / of the first dict of lists."""
    if not isinstance(saida, dict):
        return {'chaves': [], 'aninhadas': {}}
    aninhadas = {}
    for chave, valor in saida.items():
        if isinstance(valor, dict):
            aninhadas[chave] = sorted(map(str, valor))
        elif isinstance(valor, list) and valor and isinstance(valor[0], dict):
            aninhadas[chave + '[]'] = sorted(map(str, valor[0]))
    return {'chaves': sorted(map(str, saida)), 'aninhadas': aninhadas}
