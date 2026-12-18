# -*- coding: utf-8 -*-
"""T10 — ``gzc.api``, the only door of the screen and of the MCP (decisao_admin §2.4, §5 T10).

Mandatory: D-7 (apply through the API, channel ``ui``, writes ``gzc.decisao``
and a learning event), idempotency of ``aplicar``/``aplicar_lote``/``importar``,
the batch skips a line whose fingerprint changed, the circuit breaker blocks
the batch, company isolation in every method that takes a line, Operator ×
Manager, JSON-serializable output and the exact shape of
``static/tests/fixtures.js`` (V9).
"""
import base64
import json
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import auditoria, sugestoes

from .test_aplicador import AplicadorCommon
from .test_importador import gerar_ofx

CNPJ = '11.222.333/0001-81'

# ---------------------------------------------------------------------------
# static/tests/fixtures.js converted to Python (V9 contract). Only the shapes
# matter: every key below must exist in the API answer, recursively.
# ---------------------------------------------------------------------------
_EMPRESA = {'id': 1, 'sigla': 'FOR'}
_ITEM = {'aml_id': 5001, 'data': '2026-08-20', 'vencimento': '2026-09-06', 'documento': 'NF 1236',
         'parceiro': 'Truxton Properties', 'conta': '2.1.01 Suppliers', 'original': 1181.25,
         'em_aberto': 1181.25, 'tipo': 'titulo', 'reservado_por': None}
FIXTURE_LINHA_FILA = {
    'id': 102, 'data': '2026-09-05', 'historico': 'PIX ENV TRUXTON PROP', 'valor': -1181.25,
    'moeda': 1, 'empresa': _EMPRESA, 'estado': 'pendente', 'exibicao': 'pronto',
    'resumo': 'Payable NF 1236',
    'chips': [{'codigo': 'valor_exato', 'texto': 'exact amount', 'forca': 'forte'}],
    'acao_principal': {'rotulo': "Pay Truxton's bill", 'acao': 'casar'}, 'bloqueios': [],
}
FIXTURE_FILA = {
    'linhas': [FIXTURE_LINHA_FILA], 'total': 1,
    'contadores': {'pendentes': 7, 'prontos': 3, 'aguardando_par': 0, 'depois': 0, 'feitas': 0},
    'saldo': {'banco': 48210.33, 'sistema': 47905.08, 'diferenca': 305.25,
              'data_saldo': '2026-09-30', 'progresso': {'feitas': 212, 'total': 241}},
    'config_pendente': [], 'empresas_marcadas': [_EMPRESA],
}
FIXTURE_DETALHE_CASAR = {
    'alternativas': [], 'categorias_habituais': [], 'par': None,
    # CONC12: what was booked (Done panel) — ``False`` while the line is not reconciled.
    'feita': False,
    'acoes_permitidas': ['casar', 'lancar', 'transferir'],
    'linha': {'id': 102, 'data': '2026-09-05', 'historico': 'PIX ENV TRUXTON PROP',
              'valor': -1181.25, 'moeda': 1, 'empresa': _EMPRESA,
              'journal': {'id': 11, 'nome': 'Santander FOR'}, 'documento': '12.345.678/0001-90',
              'move_id': 9102},
    'sugestao': {
        'acao': 'casar', 'faixa': 'verde', 'exibicao': 'pronto', 'camada': 'L2_documento',
        'alvo': {'aml_ids': [5001], 'valores': {}, 'linhas_irmas': [], 'rateio': [],
                 'partner_id': 9, 'descricao': 'Payable · Truxton Properties · NF 1236',
                 'itens': [_ITEM]},
        'diferenca': None,
        'motivos': ['exact amount', 'tax ID matches', '1 day before due'],
        'evidencias': [{'codigo': 'valor_exato', 'forca': 'forte', 'texto': 'exact amount'}],
        'bloqueios': [], 'impressao': 'imp102',
    },
}
FIXTURE_DETALHE_LANCAR_ALVO = {
    'rateio': [{'account_id': 79, 'valor': 12.0, 'partner_id': False, 'product_id': None,
                'analytic_distribution': {}, 'rotulo': 'PIX ENV CENTRAL PARKING'}],
    'descricao': 'Post to Parking (3.1.07)',
}
FIXTURE_ALTERNATIVA = {
    'acao': 'casar', 'exibicao': 'atencao', 'rotulo': 'Gateway Motors · NF 449 · due 12/09',
    'valor': 411.35,
    'alvo': {'aml_ids': [5101], 'itens': [{
        'aml_id': 5101, 'documento': 'NF 449', 'parceiro': 'Gateway Motors', 'em_aberto': 411.35,
        'original': 411.35, 'data': '2026-08-12', 'vencimento': '2026-09-12', 'tipo': 'titulo',
        'reservado_por': None}]},
}
FIXTURE_CATEGORIA = {'id': 78, 'nome': 'Bank fees', 'codigo': '6.1.03'}
FIXTURE_PAR = {'linha_id': 8820, 'data': '2026-09-06', 'valor': 20000.0,
               'historico': 'TED REC 65.432.111/0001-00', 'empresa': _EMPRESA,
               'journal': {'id': 12, 'nome': 'Santander MFU'}}
FIXTURE_CANDIDATOS = {'candidatos': [_ITEM], 'total': 1}
FIXTURE_SIMULAR = {
    'ok': True, 'linhas_lancamento': [],
    'soma': {'extrato': 2480.0, 'selecionado': 2500.0, 'falta': -20.0},
    'diferenca': {'valor': -20.0, 'material': False, 'conta_sugerida': 78,
                  'opcoes': [{'modo': 'baixar', 'account_id': 78, 'rotulo': 'Bank fees (6.1.03)'}]},
    'avisos': [], 'bloqueios': [],
}
FIXTURE_APLICAR = {'ok': True, 'repetida': False, 'decisao_id': 7102, 'move_id': 9102,
                   'proxima_linha_id': False, 'mensagem': 'Reconciled'}
#: Contract-level objects whose key set is fixed (decisao_admin §2.4).
CHAVES_LINHA_FILA = set(FIXTURE_LINHA_FILA)


def _codigo(erro):
    return (getattr(erro, 'context', None) or {}).get('gzc', {}).get('codigo')


class ApiCommon(AplicadorCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cliente = cls.env['res.partner'].create(
            {'name': 'Zeta Ortodontia', 'vat': CNPJ, 'company_id': False})
        cls.Api = cls.env['gzc.api']
        cls.operador = cls.criar_usuario('gzc_t10_op', 'gz_conciliacao.group_gzc_operador')
        cls.operador_ab = cls.criar_usuario('gzc_t10_op_ab', 'gz_conciliacao.group_gzc_operador',
                                            siglas=('A', 'B'))
        cls.gestor = cls.criar_usuario('gzc_t10_gestor', 'gz_conciliacao.group_gzc_gestor')
        cls.despesa = cls.dados['A']['default_account_expense']

    def api(self, usuario=None, siglas=('A',)):
        env = self.env if usuario is None else self.env(user=usuario)
        empresas = [self.empresas[s].id for s in siglas]
        return env['gzc.api'].with_context(allowed_company_ids=empresas)

    def pronta(self, valor=250.0, sigla='A', data='2026-09-10'):
        """Receivable with the partner's CNPJ + matching line → Ready (real engine)."""
        titulo = self.titulo(valor, sigla=sigla, parceiro=self.cliente, vencimento=data)
        linha = self.criar_linha(sigla, valor=valor, data=data,
                                 texto='PIX RECEBIDO %s ZETA ORTODONTIA' % CNPJ)
        sugestoes.recalcular(self.env, linhas=linha)
        return linha, titulo

    def assert_json(self, valor):
        json.dumps(valor)  # raises TypeError on recordsets, dates, sets...
        return valor

    def assert_chaves(self, fixture, real, caminho='$'):
        """Every key of the fixture exists in the answer, recursively (lists: 1st item)."""
        if isinstance(fixture, dict):
            self.assertIsInstance(real, dict, caminho)
            faltando = sorted(set(fixture) - set(real))
            self.assertFalse(faltando, "%s: keys missing in the API answer: %s" % (caminho, faltando))
            for chave, sub in fixture.items():
                if isinstance(sub, (dict, list)) and real[chave] not in (None, False):
                    self.assert_chaves(sub, real[chave], '%s.%s' % (caminho, chave))
        elif isinstance(fixture, list) and fixture and real:
            self.assertIsInstance(real, list, caminho)
            self.assert_chaves(fixture[0], real[0], caminho + '[0]')


@tagged('post_install', '-at_install', 'gzc_t10')
class TestApiAplicar(ApiCommon):

    def test_d7_aplicar_pela_api_canal_ui_grava_decisao_e_aprendizado(self):
        linha = self.criar_linha('A', valor=-12.0, texto='PIX ENVIADO ESTACIONAMENTO CENTRAL PARK')
        api = self.api(self.operador)
        res = self.assert_json(api.aplicar(linha.id, {
            'acao': 'lancar',
            'rateio': [{'account_id': self.despesa.id, 'valor': 12.0, 'rotulo': 'Estacionamento'}],
        }, 'k-d7'))
        self.assertTrue(res['ok'])
        self.assertFalse(res['repetida'])
        self.assertEqual(set(res), set(FIXTURE_APLICAR))
        decisao = self.env['gzc.decisao'].browse(res['decisao_id'])
        self.assertEqual((decisao.canal, decisao.acao, decisao.statement_line_id, decisao.user_id),
                         ('ui', 'lancar', linha, self.operador))
        self.assertEqual(decisao.chave, 'k-d7')
        self.assertTrue(linha.is_reconciled)
        eventos = self.env['gzc.padrao.evento'].sudo().search(
            [('statement_line_id', '=', linha.id), ('tipo', '=', 'positivo')])
        self.assertTrue(eventos, "applying through the API must teach the learning service")
        self.assertEqual(eventos.padrao_id.destino_account_id, self.despesa)
        self.assertEqual(eventos.decisao_id, decisao)

    def test_aplicar_idempotente(self):
        linha, titulo = self.pronta()
        api = self.api(self.operador)
        decisao = {'acao': 'casar', 'aml_ids': titulo.ids}
        r1 = api.aplicar(linha.id, decisao, 'k-idem')
        r2 = api.aplicar(linha.id, decisao, 'k-idem')
        self.assertFalse(r1['repetida'])
        self.assertTrue(r2['repetida'])
        self.assertEqual(r1['decisao_id'], r2['decisao_id'])
        self.assertEqual(self.env['gzc.decisao'].search_count(
            [('statement_line_id', '=', linha.id)]), 1)

    def test_aplicar_conflito_linha_ja_conciliada(self):
        linha = self.criar_linha('A', valor=-30.0, texto='TARIFA')
        api = self.api(self.operador)
        decisao = {'acao': 'lancar', 'rateio': [{'account_id': self.despesa.id, 'valor': 30.0}]}
        api.aplicar(linha.id, decisao, 'k-1')
        with self.assertRaises(UserError) as erro:
            api.aplicar(linha.id, decisao, 'k-2')
        self.assertEqual(_codigo(erro.exception), 'conflict')
        self.assertIn(self.operador.name, str(erro.exception))

    def test_aplicar_linha_apagada_e_conflito(self):
        linha = self.criar_linha('A', valor=-30.0, texto='TARIFA')
        linha_id = linha.id
        linha.sudo().unlink()
        with self.assertRaises(UserError) as erro:
            self.api(self.operador).aplicar(linha_id, {'acao': 'lancar'}, 'k')
        self.assertEqual(_codigo(erro.exception), 'conflict')

    def test_aplicar_sugestao_mudou(self):
        linha, titulo = self.pronta()
        with self.assertRaises(UserError) as erro:
            self.api(self.operador).aplicar(linha.id, {
                'acao': 'casar', 'aml_ids': titulo.ids, 'sugestao_impressao': 'velha'}, 'k')
        self.assertEqual(_codigo(erro.exception), 'changed')
        self.assertFalse(linha.is_reconciled)

    def test_proxima_linha(self):
        l1 = self.criar_linha('A', valor=-30.0, data='2026-09-10', texto='TARIFA 1')
        l2 = self.criar_linha('A', valor=-31.0, data='2026-09-11', texto='TARIFA 2')
        res = self.api(self.operador).aplicar(l1.id, {
            'acao': 'lancar', 'rateio': [{'account_id': self.despesa.id, 'valor': 30.0}]}, 'k')
        self.assertEqual(res['proxima_linha_id'], l2.id)


@tagged('post_install', '-at_install', 'gzc_t10')
class TestApiLote(ApiCommon):

    def test_lote_idempotente_e_pula_impressao_mudada(self):
        l1, _t1 = self.pronta(250.0)
        l2, t2 = self.pronta(310.0)
        for linha in (l1, l2):
            self.assertEqual(linha.gzc_sugestao_id.exibicao, 'pronto', linha.gzc_sugestao_id.dados)
        # The open amount of the second item changes after the suggestion (partial receipt).
        dados = self.dados['A']
        pagamento = self.env['account.move'].sudo().create({
            'move_type': 'entry', 'journal_id': dados['default_journal_misc'].id,
            'date': '2026-09-02',
            'line_ids': [
                Command.create({'account_id': dados['default_account_receivable'].id,
                                'partner_id': self.cliente.id, 'balance': -10.0, 'name': 'Parcial'}),
                Command.create({'account_id': dados['default_account_revenue'].id,
                                'balance': 10.0, 'name': 'Contra'}),
            ]})
        pagamento.action_post()
        (t2 | pagamento.line_ids.filtered(lambda l: l.account_id == t2.account_id)).reconcile()
        api = self.api(self.operador)
        res = self.assert_json(api.aplicar_lote([l1.id, l2.id], 'k-lote'))
        self.assertEqual(res['feitas'], [l1.id])
        self.assertEqual([p['id'] for p in res['puladas']], [l2.id])
        self.assertTrue(l1.is_reconciled)
        self.assertFalse(l2.is_reconciled)
        decisao = self.env['gzc.decisao'].search([('statement_line_id', '=', l1.id)])
        self.assertEqual((decisao.canal, decisao.lote_id.id, decisao.lote_id.tipo),
                         ('lote', res['lote_id'], 'confirmar'))
        self.assertFalse(decisao.revisar)
        # Same key again: same batch, nothing new.
        res2 = api.aplicar_lote([l1.id, l2.id], 'k-lote')
        self.assertTrue(res2['repetida'])
        self.assertEqual(res2['feitas'], [l1.id])
        self.assertEqual(res2['lote_id'], res['lote_id'])
        self.assertEqual(self.env['gzc.lote'].search_count([('chave', '=', 'k-lote')]), 1)
        self.assertEqual(self.env['gzc.decisao'].search_count([('chave', '=', 'k-lote')]), 1)

    def test_lote_so_prontos(self):
        linha = self.criar_linha('A', valor=-12.0, texto='SEM SUGESTAO NENHUMA')
        sugestoes.recalcular(self.env, linhas=linha)
        res = self.api(self.operador).aplicar_lote([linha.id], 'k')
        self.assertEqual(res['feitas'], [])
        self.assertEqual(res['puladas'][0]['id'], linha.id)

    def test_disjuntor_bloqueia_lote(self):
        linha, _titulo = self.pronta()
        api = self.api(self.operador)
        with patch.object(auditoria, 'disjuntor_ativo', create=True, return_value=True):
            with self.assertRaises(UserError):
                api.aplicar_lote([linha.id], 'k-disj')
        self.assertFalse(linha.is_reconciled)
        self.empresas['A'].sudo().gzc_disjuntor_ativo = True
        with self.assertRaises(UserError):
            api.aplicar_lote([linha.id], 'k-disj-2')
        self.assertFalse(self.env['gzc.lote'].search([('chave', 'in', ('k-disj', 'k-disj-2'))]))

    def test_lote_maximo(self):
        self.empresas['A'].sudo().gzc_lote_max = 1
        l1 = self.criar_linha('A', valor=-1.0)
        l2 = self.criar_linha('A', valor=-2.0)
        with self.assertRaises(UserError):
            self.api(self.operador).aplicar_lote([l1.id, l2.id], 'k')

    def test_classificar_lote_recusa_com_candidato(self):
        com_titulo, _titulo = self.pronta(480.0)
        sem = self.criar_linha('A', valor=-77.0, texto='COMPRA MATERIAL ESCRITORIO')
        res = self.assert_json(self.api(self.operador).classificar_lote(
            [com_titulo.id, sem.id], [{'account_id': self.despesa.id}], 'k-cls'))
        self.assertEqual(res['feitas'], [sem.id])
        self.assertEqual([p['id'] for p in res['puladas']], [com_titulo.id])
        self.assertFalse(com_titulo.is_reconciled)
        self.assertTrue(sem.is_reconciled)
        decisao = self.env['gzc.decisao'].search([('statement_line_id', '=', sem.id)])
        self.assertEqual(decisao.lote_id.tipo, 'classificar')
        again = self.api(self.operador).classificar_lote(
            [com_titulo.id, sem.id], [{'account_id': self.despesa.id}], 'k-cls')
        self.assertTrue(again['repetida'])
        self.assertEqual(again['feitas'], [sem.id])

    def test_classificar_lote_rateio_percentual(self):
        linha = self.criar_linha('A', valor=-100.0, texto='DESPESAS DIVERSAS')
        outra = self.dados['A']['default_account_revenue']
        res = self.api(self.operador).classificar_lote([linha.id], [
            {'account_id': self.despesa.id, 'percentual': 60},
            {'account_id': outra.id, 'percentual': 40}], 'k')
        self.assertEqual(res['feitas'], [linha.id])
        valores = sorted(linha.move_id.line_ids.filtered(
            lambda l: l.account_id in (self.despesa | outra)).mapped('balance'))
        self.assertEqual(valores, [40.0, 60.0])


@tagged('post_install', '-at_install', 'gzc_t10')
class TestApiIsolamentoGrupos(ApiCommon):

    def test_isolamento_todos_os_metodos_com_linha(self):
        linha_b = self.criar_linha('B', valor=-50.0, texto='TARIFA B')
        api = self.api(self.operador)          # only company A
        api_ab = self.api(self.operador_ab)     # has B, but only A selected
        decisao = {'acao': 'lancar',
                   'rateio': [{'account_id': self.dados['B']['default_account_expense'].id,
                               'valor': 50.0}]}
        chamadas = {
            'detalhe': lambda a: a.detalhe(linha_b.id),
            'buscar_candidatos': lambda a: a.buscar_candidatos(linha_b.id),
            'simular': lambda a: a.simular(linha_b.id, decisao),
            'aplicar': lambda a: a.aplicar(linha_b.id, decisao, 'k'),
            'aplicar_lote': lambda a: a.aplicar_lote([linha_b.id], 'k'),
            'classificar_lote': lambda a: a.classificar_lote(
                [linha_b.id], [{'account_id': self.despesa.id}], 'k'),
            'desfazer': lambda a: a.desfazer([linha_b.id], 'motivo', 'k'),
            'adiar': lambda a: a.adiar([linha_b.id], '2099-01-01', 'motivo', None, 'k'),
            'recalcular': lambda a: a.recalcular([linha_b.id]),
            'regra_previa': lambda a: a.regra_previa({'linha_id': linha_b.id}),
        }
        for nome, chamada in chamadas.items():
            for env_api in (api, api_ab):
                with self.subTest(metodo=nome, usuario=env_api.env.user.login):
                    with self.assertRaises(AccessError):
                        chamada(env_api)
        self.assertFalse(linha_b.is_reconciled)
        self.assertFalse(linha_b.gzc_adiada_ate)
        # Selecting B in the switcher opens it.
        self.assertTrue(self.api(self.operador_ab, ('A', 'B')).detalhe(linha_b.id))

    def test_fila_so_empresas_selecionadas(self):
        self.criar_linha('A', valor=-1.0, texto='LINHA A')
        self.criar_linha('B', valor=-2.0, texto='LINHA B')
        fila = self.api(self.operador_ab, ('A',)).fila({'aba': 'pendentes'})
        self.assertEqual({l['empresa']['id'] for l in fila['linhas']}, {self.empresas['A'].id})
        self.assertEqual([e['id'] for e in fila['empresas_marcadas']], [self.empresas['A'].id])
        # Asking for B while only A is selected does not reveal B.
        fila = self.api(self.operador_ab, ('A',)).fila({
            'aba': 'pendentes', 'company_ids': [self.empresas['B'].id]})
        self.assertEqual(fila['linhas'], [])
        fila = self.api(self.operador_ab, ('A', 'B')).fila({'aba': 'pendentes'})
        self.assertEqual({l['empresa']['id'] for l in fila['linhas']},
                         {self.empresas['A'].id, self.empresas['B'].id})

    def test_operador_x_gestor(self):
        linha = self.criar_linha('A', valor=-30.0, texto='TARIFA')
        decisao = {'acao': 'lancar', 'rateio': [{'account_id': self.despesa.id, 'valor': 30.0}]}
        self.api(self.operador).aplicar(linha.id, decisao, 'k')
        dec = self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)])
        padrao = self.env['gzc.padrao'].sudo().create({
            'company_id': self.empresas['A'].id, 'sentido': 'saida', 'tipo': 'classificacao',
            'tipo_chave': 'texto', 'chave': 'tarifa x', 'destino_account_id': self.despesa.id})
        op, ge = self.api(self.operador), self.api(self.gestor)
        restritos = {
            'marcar_revisado': lambda a: a.marcar_revisado(dec.ids),
            'padrao_esquecer': lambda a: a.padrao_esquecer(padrao.id, 'k-esq'),
            'reconstruir_aprendizado': lambda a: a.reconstruir_aprendizado(),
            'fila revisar': lambda a: a.fila({'aba': 'revisar'}),
            'regra_salvar automatica': lambda a: a.regra_salvar(
                {'trigger': 'auto_reconcile'}, False, 'k-r', 'token'),
        }
        for nome, chamada in restritos.items():
            with self.subTest(metodo=nome):
                with self.assertRaises(AccessError):
                    chamada(op)
        self.assertEqual(ge.marcar_revisado(dec.ids), {'feitas': dec.ids})
        self.assertEqual(ge.padrao_esquecer(padrao.id, 'k-esq'), {'ok': True, 'repetida': False})
        self.assertEqual(padrao.estado, 'revogado')
        self.assertEqual(ge.reconstruir_aprendizado()['agendadas'], [self.empresas['A'].id])
        self.assertIn('linhas', ge.fila({'aba': 'revisar'}))
        # Undoing several lines needs a Manager; one own line of today does not.
        l2 = self.criar_linha('A', valor=-31.0, texto='TARIFA 2')
        self.api(self.operador).aplicar(l2.id, dict(decisao, rateio=[
            {'account_id': self.despesa.id, 'valor': 31.0}]), 'k2')
        with self.assertRaises(AccessError):
            op.desfazer([linha.id, l2.id], 'erro', 'k-d')
        res = op.desfazer([l2.id], 'erro', 'k-d1')
        self.assertEqual(res['feitas'], [l2.id])
        self.assertFalse(l2.is_reconciled)

    def test_sem_grupo(self):
        usuario = self.criar_usuario('gzc_t10_nada', 'account.group_account_readonly')
        with self.assertRaises(AccessError):
            self.api(usuario).fila({})


@tagged('post_install', '-at_install', 'gzc_t10')
class TestApiFormato(ApiCommon):

    def test_formato_identico_as_fixtures_e_json(self):
        linha, titulo = self.pronta(1181.25)
        lancar = self.criar_linha('A', valor=-59.55, texto='TARIFA PACOTE SERVICOS')
        self.env['account.reconcile.model'].create({
            'name': 'Tarifas', 'company_id': self.empresas['A'].id, 'gzc_sentido': 'saida',
            'match_label': 'contains', 'match_label_param': 'TARIFA',
            'line_ids': [Command.create({'account_id': self.despesa.id, 'amount_type': 'percentage',
                                         'amount_string': '100'})]})
        sugestoes.recalcular(self.env, linhas=lancar)
        api = self.api(self.operador)
        fila = self.assert_json(api.fila({'aba': 'pendentes'}))
        self.assertEqual(set(fila), set(FIXTURE_FILA))
        self.assert_chaves(FIXTURE_FILA, fila)
        for item in fila['linhas']:
            self.assertEqual(set(item), CHAVES_LINHA_FILA)
        item = next(l for l in fila['linhas'] if l['id'] == linha.id)
        self.assertEqual(item['exibicao'], 'pronto')
        self.assertTrue(item['chips'], "every suggestion shown has at least one chip (§6 item 8)")
        self.assertEqual(item['acao_principal'], {'rotulo': 'Receive invoice from Zeta Ortodontia',
                                                  'acao': 'casar'})
        item_lancar = next(l for l in fila['linhas'] if l['id'] == lancar.id)
        self.assertEqual(item_lancar['acao_principal']['acao'], 'lancar')
        self.assertEqual(item_lancar['acao_principal']['rotulo'], 'Post to %s' % self.despesa.name)

        detalhe = self.assert_json(api.detalhe(linha.id))
        self.assertEqual(set(detalhe), set(FIXTURE_DETALHE_CASAR))
        self.assert_chaves(FIXTURE_DETALHE_CASAR, detalhe)
        self.assertEqual(set(detalhe['sugestao']), set(FIXTURE_DETALHE_CASAR['sugestao']))
        self.assertEqual(detalhe['sugestao']['alvo']['aml_ids'], titulo.ids)
        self.assertEqual(detalhe['linha']['documento'], CNPJ)
        self.assertEqual(detalhe['sugestao']['alvo']['itens'][0]['em_aberto'], 1181.25)
        detalhe_lancar = self.assert_json(api.detalhe(lancar.id))
        self.assert_chaves(FIXTURE_DETALHE_LANCAR_ALVO, detalhe_lancar['sugestao']['alvo'])
        self.assertEqual(detalhe_lancar['sugestao']['alvo']['rateio'][0]['valor'], 59.55)

        cands = self.assert_json(api.buscar_candidatos(linha.id))
        self.assertEqual(set(cands), set(FIXTURE_CANDIDATOS))
        self.assert_chaves(FIXTURE_CANDIDATOS, cands)
        self.assertEqual(set(cands['candidatos'][0]), set(_ITEM))

        sim = self.assert_json(api.simular(linha.id, {'acao': 'casar', 'aml_ids': titulo.ids}))
        self.assertEqual(set(sim), set(FIXTURE_SIMULAR))
        self.assertTrue(sim['ok'], sim)
        self.assertEqual(sim['soma'], {'extrato': 1181.25, 'selecionado': 1181.25, 'falta': 0.0})
        self.assertTrue(sim['linhas_lancamento'])

        res = self.assert_json(api.aplicar(linha.id, {
            'acao': 'casar', 'aml_ids': titulo.ids,
            'sugestao_impressao': detalhe['sugestao']['impressao']}, 'k-fmt'))
        self.assertEqual(set(res), set(FIXTURE_APLICAR))
        decisao = self.env['gzc.decisao'].browse(res['decisao_id'])
        self.assertEqual(decisao.resultado, 'aceitou')

    def test_simular_diferenca_e_nada_gravado(self):
        titulo = self.titulo(2500.0, parceiro=self.cliente)
        linha = self.criar_linha('A', valor=2480.0, texto='TED RECEBIDA ZETA')
        api = self.api(self.operador)
        antes = len(linha.move_id.line_ids)
        sim = self.assert_json(api.simular(linha.id, {'acao': 'casar', 'aml_ids': titulo.ids}))
        self.assert_chaves(FIXTURE_SIMULAR, sim)
        self.assertEqual(sim['soma'], {'extrato': 2480.0, 'selecionado': 2500.0, 'falta': -20.0})
        self.assertEqual(sim['diferenca']['valor'], -20.0)
        self.assertTrue(sim['diferenca']['material'])
        self.assertEqual({o['modo'] for o in sim['diferenca']['opcoes']}, {'baixar', 'parcial'})
        self.assertFalse(sim['ok'])           # no way chosen yet
        sim = api.simular(linha.id, {'acao': 'casar', 'aml_ids': titulo.ids,
                                     'diferenca': {'modo': 'parcial', 'account_id': None}})
        self.assertTrue(sim['ok'], sim)
        self.assertEqual(len(linha.move_id.line_ids), antes)
        self.assertFalse(linha.is_reconciled)
        self.assertAlmostEqual(titulo.amount_residual, 2500.0)

    def test_detalhe_atencao_sem_preselecao_e_alternativas(self):
        t1 = self.titulo(411.35, tipo='pagar', vencimento='2026-09-12')
        t2 = self.titulo(411.35, tipo='pagar', vencimento='2026-10-10')
        linha = self.criar_linha('A', valor=-411.35, data='2026-09-10', texto='PIX ENV GATEWAY')
        sugestoes.recalcular(self.env, linhas=linha)
        detalhe = self.assert_json(self.api(self.operador).detalhe(linha.id))
        if detalhe['sugestao']['exibicao'] != 'atencao':
            self.fail("engine did not classify the case as Attention: %s" % detalhe["sugestao"])
        self.assertTrue(detalhe['alternativas'])
        self.assert_chaves(FIXTURE_ALTERNATIVA, detalhe['alternativas'][0])
        ids = {i for a in detalhe['alternativas'] for i in a['alvo']['aml_ids']}
        self.assertTrue(ids <= set((t1 | t2).ids))

    def test_categorias_habituais_e_par(self):
        for i in range(2):
            l = self.criar_linha('A', valor=-10.0 - i, texto='DESPESA %s' % i)
            self.api(self.operador).aplicar(l.id, {'acao': 'lancar', 'rateio': [
                {'account_id': self.despesa.id, 'valor': 10.0 + i}]}, 'k%s' % i)
        nova = self.criar_linha('A', valor=-5.0, texto='OUTRA DESPESA')
        detalhe = self.api(self.operador).detalhe(nova.id)
        self.assertTrue(detalhe['categorias_habituais'])
        self.assert_chaves(FIXTURE_CATEGORIA, detalhe['categorias_habituais'][0])
        self.assertEqual(detalhe['categorias_habituais'][0]['id'], self.despesa.id)
        # Intercompany pair visible with the user's own rights.
        a = self.criar_linha('A', valor=-700.0, texto='TED ENVIADA')
        b = self.criar_linha('B', valor=700.0, texto='TED RECEBIDA')
        a.sudo().gzc_linha_par_id = b
        par = self.api(self.operador_ab, ('A', 'B')).detalhe(a.id)['par']
        self.assert_chaves(FIXTURE_PAR, par)
        self.assertEqual((par['linha_id'], par['valor'], par['empresa']['id']),
                         (b.id, 700.0, self.empresas['B'].id))
        # Without access to B: only the id and the company badge.
        par = self.api(self.operador).detalhe(a.id)['par']
        self.assertEqual((par['linha_id'], par['valor']), (b.id, False))


@tagged('post_install', '-at_install', 'gzc_t10')
class TestApiFila(ApiCommon):

    def test_abas_contadores_e_progresso(self):
        pronta, _t = self.pronta(250.0)
        pendente = self.criar_linha('A', valor=-12.0, texto='QUALQUER')
        adiada = self.criar_linha('A', valor=-13.0, texto='DEPOIS')
        feita = self.criar_linha('A', valor=-14.0, texto='FEITA')
        api = self.api(self.operador)
        api.adiar([adiada.id], fields.Date.to_string(fields.Date.today() + timedelta(days=5)),
                  'aguardando boleto', None, 'k-ad')
        api.aplicar(feita.id, {'acao': 'lancar', 'rateio': [
            {'account_id': self.despesa.id, 'valor': 14.0}]}, 'k-f')
        fila = api.fila({'aba': 'pendentes'})
        ids = [l['id'] for l in fila['linhas']]
        self.assertIn(pronta.id, ids)
        self.assertIn(pendente.id, ids)
        self.assertNotIn(adiada.id, ids)
        c = fila['contadores']
        self.assertEqual((c['pendentes'], c['prontos'], c['depois'], c['feitas']), (2, 1, 1, 1))
        self.assertNotIn('revisar', c)
        self.assertEqual(fila['saldo']['progresso'], {'feitas': 1, 'total': 4})
        self.assertEqual([l['id'] for l in api.fila({'aba': 'prontos'})['linhas']], [pronta.id])
        self.assertEqual([l['id'] for l in api.fila({'aba': 'depois'})['linhas']], [adiada.id])
        feitas = api.fila({'aba': 'feitas'})['linhas']
        self.assertEqual([l['id'] for l in feitas], [feita.id])
        self.assertEqual(feitas[0]['acao_principal']['acao'], 'desfazer')
        self.assertIn('revisar', self.api(self.gestor).fila({})['contadores'])

    def test_busca_por_valor_e_texto(self):
        a = self.criar_linha('A', valor=-1181.25, texto='PIX ENV TRUXTON')
        b = self.criar_linha('A', valor=-50.0, texto='OUTRA')
        api = self.api(self.operador)
        self.assertEqual([l['id'] for l in api.fila({'busca': '1.181,25'})['linhas']], [a.id])
        self.assertEqual([l['id'] for l in api.fila({'busca': 'truxton'})['linhas']], [a.id])
        self.assertEqual([l['id'] for l in api.fila({'busca': '50'})['linhas']], [b.id])

    def test_recalcula_sugestao_velha_da_pagina(self):
        linha = self.criar_linha('A', valor=-12.0, texto='QUALQUER COISA')
        api = self.api(self.operador)
        api.fila({})
        sug = linha.gzc_sugestao_id
        self.assertTrue(sug, "a page line without suggestion gets one")
        velha = fields.Datetime.now() - timedelta(minutes=11)
        self.env.cr.execute("UPDATE gzc_sugestao SET calculada_em = %s WHERE id = %s",
                            (velha, sug.id))
        self.env.invalidate_all()
        api.fila({})
        self.assertGreater(linha.gzc_sugestao_id.calculada_em, velha)
        # Fresh suggestions are kept as they are.
        atual = linha.gzc_sugestao_id
        api.fila({})
        self.assertEqual(linha.gzc_sugestao_id, atual)

    def test_config_pendente(self):
        api_c = self.api(self.operador_ab, ('A', 'B'))
        fila = api_c.fila({})
        self.assertFalse([i for i in fila['config_pendente'] if i['codigo'] == 'contas_diferenca'])
        self.empresas['B'].sudo().gzc_conta_tarifa_id = False
        fila = self.api(self.operador_ab, ('A', 'B')).fila({})
        itens = [i for i in fila['config_pendente'] if i['codigo'] == 'contas_diferenca']
        self.assertEqual([i['empresa_id'] for i in itens], [self.empresas['B'].id])
        self.assertEqual(set(itens[0]), {'codigo', 'texto', 'link', 'empresa_id', 'empresa_ids'})
        self.assertFalse(itens[0]['link'], "operators get no settings link")
        # Same gap in two companies -> ONE item listing both (production: 5 companies without
        # accounts repeated the code and crashed the screen with a duplicate t-key).
        self.empresas['A'].sudo().gzc_conta_tarifa_id = False
        fila = self.api(self.operador_ab, ('A', 'B')).fila({})
        itens = [i for i in fila['config_pendente'] if i['codigo'] == 'contas_diferenca']
        self.assertEqual(len(itens), 1)
        self.assertEqual(set(itens[0]['empresa_ids']), set((self.empresas['A'] | self.empresas['B']).ids))
        codigos = [(i['codigo'], i['texto']) for i in fila['config_pendente']]
        self.assertEqual(len(codigos), len(set(codigos)))

    def test_aba_revisar_traz_decisao_id(self):
        linha = self.criar_linha('A', valor=-30.0, texto='TARIFA')
        self.api(self.operador).aplicar(linha.id, {'acao': 'lancar', 'rateio': [
            {'account_id': self.despesa.id, 'valor': 30.0}]}, 'k')
        decisao = self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)])
        decisao.sudo().write({'revisar': True})
        ge = self.api(self.gestor)
        fila = self.assert_json(ge.fila({'aba': 'revisar'}))
        self.assertEqual(fila['contadores']['revisar'], 1)
        self.assertEqual([(l['id'], l['decisao_id']) for l in fila['linhas']],
                         [(linha.id, decisao.id)])
        ge.marcar_revisado([decisao.id])
        self.assertEqual(decisao.revisado_por_id, self.gestor)
        self.assertEqual(ge.fila({'aba': 'revisar'})['linhas'], [])

    def test_aguardando_par(self):
        a = self.criar_linha('A', valor=-700.0, texto='TED ENVIADA')
        b = self.criar_linha('B', valor=700.0, texto='TED RECEBIDA')
        a.sudo().gzc_linha_par_id = b
        fila = self.api(self.operador).fila({'aba': 'aguardando_par'})
        self.assertEqual([l['id'] for l in fila['linhas']], [a.id])
        self.assertEqual(fila['contadores']['aguardando_par'], 1)


@tagged('post_install', '-at_install', 'gzc_t10')
class TestApiDiversos(ApiCommon):

    def test_adiar_com_responsavel_cria_todo_e_idempotente(self):
        linha = self.criar_linha('A', valor=-40.0, texto='BOLETO')
        api = self.api(self.operador)
        ate = fields.Date.to_string(fields.Date.today() + timedelta(days=3))
        res = api.adiar([linha.id], ate, 'falta a nota', self.gestor.id, 'k-adiar')
        self.assertEqual(res['feitas'], [linha.id])
        self.assertEqual((linha.gzc_estado, linha.gzc_responsavel_id), ('adiada', self.gestor))
        todo = self.env.ref('mail.mail_activity_data_todo')
        atividades = linha.move_id.activity_ids.filtered(lambda a: a.activity_type_id == todo)
        self.assertEqual(len(atividades), 1)
        self.assertEqual(atividades.user_id, self.gestor)
        again = api.adiar([linha.id], ate, 'falta a nota', self.gestor.id, 'k-adiar')
        self.assertTrue(again['repetida'])
        self.assertEqual(len(linha.move_id.activity_ids.filtered(
            lambda a: a.activity_type_id == todo)), 1)
        with self.assertRaises(UserError):
            api.adiar([linha.id], fields.Date.to_string(fields.Date.today()), 'x', None, 'k2')

    def test_buscar_candidatos_busca_expressao_e_reserva(self):
        titulo = self.titulo(1480.0, parceiro=self.cliente)
        outro = self.titulo(900.0, parceiro=self.partner_b)
        linha = self.criar_linha('A', valor=1480.0, texto='DEPOSITO')
        rival = self.criar_linha('A', valor=1480.0, texto='DEPOSITO 2')
        api = self.api(self.operador)
        self.assertEqual([c['aml_id'] for c in api.buscar_candidatos(linha.id, '=1500-20')[
            'candidatos']], titulo.ids)
        self.assertEqual([c['aml_id'] for c in api.buscar_candidatos(linha.id, 'zeta')[
            'candidatos']], titulo.ids)
        todos = api.buscar_candidatos(linha.id)
        self.assertEqual({c['aml_id'] for c in todos['candidatos']}, set((titulo | outro).ids))
        # A suggestion of another line reserves the item.
        self.env['gzc.sugestao'].sudo().create({'statement_line_id': rival.id, 'acao': 'casar',
                                         'aml_ids': [Command.set(titulo.ids)]})
        item = next(c for c in api.buscar_candidatos(linha.id)['candidatos']
                    if c['aml_id'] == titulo.id)
        self.assertEqual(item['reservado_por']['linha_id'], rival.id)
        # Outgoing line: receivables are not proposed.
        saida = self.criar_linha('A', valor=-1480.0, texto='PAGAMENTO')
        self.assertEqual(api.buscar_candidatos(saida.id)['candidatos'], [])

    def test_importar_previa_e_importar_idempotente(self):
        journal = self.dados['A']['default_journal_bank']
        ofx = gerar_ofx([('20260910', '-35.00', 'TARIFA', 'F1'),
                         ('20260911', '120.00', 'PIX RECEBIDO', 'F2')], '20260910', '20260911')
        api = self.api(self.operador)
        previa = self.assert_json(api.importar_previa(journal.id, 'extrato.ofx',
                                                      base64.b64encode(ofx).decode()))
        self.assertTrue(previa['token'], previa)
        self.assertEqual(previa['n']['novas'], 2)
        r1 = self.assert_json(api.importar(previa['token'], [], 'k-imp'))
        r2 = api.importar(previa['token'], [], 'k-imp')
        self.assertEqual(r1['importacao_id'], r2['importacao_id'])
        self.assertTrue(r2['repetida'])
        self.assertEqual(self.env['gzc.importacao'].search_count(
            [('journal_id', '=', journal.id), ('estado', '=', 'importada')]), 1)
        desfeito = api.desfazer_importacao(r1['importacao_id'], 'k-undo')
        self.assertTrue(desfeito['ok'])
        # Journal of an unselected company.
        with self.assertRaises(AccessError):
            self.api(self.operador_ab, ('A',)).importar_previa(
                self.dados['B']['default_journal_bank'].id, 'x.ofx', base64.b64encode(ofx).decode())

    def test_padroes_promover_e_recalcular(self):
        padrao = self.env['gzc.padrao'].sudo().create({
            'company_id': self.empresas['A'].id, 'sentido': 'saida', 'tipo': 'classificacao',
            'tipo_chave': 'texto', 'chave': 'estacionamento', 'destino_account_id': self.despesa.id,
            'n_pos': 4})
        self.env['gzc.padrao'].sudo().create({
            'company_id': self.empresas['C'].id, 'sentido': 'saida', 'tipo': 'classificacao',
            'tipo_chave': 'texto', 'chave': 'outra', 'destino_account_id':
                self.dados['C']['default_account_expense'].id})
        api = self.api(self.operador)
        lista = self.assert_json(api.padroes({}))
        self.assertEqual([p['id'] for p in lista['padroes']], padrao.ids)
        vals = self.assert_json(api.padrao_promover(padrao.id))
        self.assertEqual(vals['condicoes']['texto'], 'estacionamento')
        self.assertEqual(vals['acao']['linhas'][0]['account_id'], self.despesa.id)
        self.assertEqual((vals['trigger'], vals['destino']), ('manual', 'sugerir'))
        linha = self.criar_linha('A', valor=-9.0, texto='X')
        self.assertEqual(api.recalcular([linha.id])['n'], 1)
        self.assertTrue(linha.gzc_sugestao_id)
        self.assertGreaterEqual(api.recalcular(journal_id=linha.journal_id.id)['n'], 1)

    def test_erros_acionaveis(self):
        api = self.api(self.operador)
        with self.assertRaises(UserError):
            api.fila({'aba': 'inexistente'})
        with self.assertRaises(UserError):
            api.aplicar(self.criar_linha('A', valor=-1.0).id, {'acao': 'lancar'}, '')

    # ------------------------------------------------- T11 / T13 delegation
    def _funcao(self, modulo, nome):
        try:
            mod = __import__('odoo.addons.gz_conciliacao.services.%s' % modulo, fromlist=[nome])
        except ImportError:
            return None
        return getattr(mod, nome, None)

    def test_regra_previa_e_salvar_delegam(self):
        if not (self._funcao('regras', 'previa') and self._funcao('regras', 'salvar')):
            self.skipTest("services/regras.py (T11) not available yet")
        linha = self.criar_linha('A', valor=-59.55, texto='TARIFA PACOTE SERVICOS')
        vals = {
            'linha_id': linha.id, 'nome': 'Tarifas Santander',
            'condicoes': {'texto': 'TARIFA PACOTE', 'sentido': 'saida', 'journal_ids': [],
                          'documento': '', 'partner_ids': [],
                          'valor': {'op': False, 'min': False, 'max': False}},
            'acao': {'linhas': [{'account_id': self.despesa.id, 'amount_type': 'percentage',
                                 'amount_string': '100'}]},
            'destino': 'sugerir', 'trigger': 'manual', 'company_ids': [self.empresas['A'].id],
        }
        api = self.api(self.operador)
        previa = self.assert_json(api.regra_previa(vals))
        self.assertIn('token', previa)
        self.assertIn('pendentes', previa)
        res = self.assert_json(api.regra_salvar(dict(vals, previa_token=previa['token']), True,
                                                'k-regra'))
        self.assertTrue(res['regra_ids'])
        again = api.regra_salvar(vals, True, 'k-regra', previa['token'])
        self.assertEqual(again['regra_ids'], res['regra_ids'])

    def test_saldo_delega(self):
        if not self._funcao('saldo', 'saldo'):
            self.skipTest("services/saldo.py (T13) not available yet")
        journal = self.dados['A']['default_journal_bank']
        res = self.assert_json(self.api(self.operador).saldo(journal.id, '2026-09-30'))
        for chave in ('banco', 'sistema', 'diferenca', 'explicacao'):
            self.assertIn(chave, res)
        with self.assertRaises(AccessError):
            self.api(self.operador).saldo(self.dados['B']['default_journal_bank'].id)
        fila = self.api(self.operador).fila({'journal_ids': [journal.id]})
        self.assertIn('diferenca', fila['saldo'])

    def test_metricas_delega(self):
        if not self._funcao('auditoria', 'metricas'):
            self.skipTest("auditoria.metricas (T13) not available yet")
        res = self.assert_json(self.api(self.operador).metricas([self.empresas['A'].id], {}))
        for chave in ('precisao_verde', 'precisao_confira', 'um_clique', 'automatico',
                      'pendencias_idade', 'disjuntor'):
            self.assertIn(chave, res)
