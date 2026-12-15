# -*- coding: utf-8 -*-
"""T11 — rules: preview, save, ready-made Brazilian rules (decisao_admin §2.4, §2.7, §3.3 L3)."""
import uuid
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import aplicador
from odoo.addons.gz_conciliacao.services import contexto as svc_contexto
from odoo.addons.gz_conciliacao.services import regras as svc_regras
from odoo.addons.gz_conciliacao.services import sugestoes as svc_sugestoes

from .test_candidatos import CNPJ, CNPJ_LIMPO, CenarioT9

TEXTO = 'TARIFA PACOTE SERVICOS'


@tagged('post_install', '-at_install', 'gzc_t11')
class TestRegras(CenarioT9):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dia = fields.Date.today() - timedelta(days=5)
        cls.despesa = {s: cls.dados[s]['default_account_expense'] for s in ('A', 'B', 'C')}
        cls.receita_a = cls.dados['A']['default_account_revenue']

    # ---------------------------------------------------------------- helpers
    def vals(self, texto=TEXTO, sigla='A', **extra):
        linha = {'account_id': self.despesa[sigla].id, 'amount_type': 'percentage',
                 'amount_string': '100'}
        linha.update(extra.pop('linha', {}))
        vals = {'nome': 'Tarifa', 'condicoes': {'texto': texto, 'sentido': 'saida'},
                'acao': {'linhas': [linha]}, 'destino': 'sugerir', 'trigger': 'manual',
                'company_ids': [self.empresas[sigla].id]}
        vals.update(extra)
        return vals

    def linha(self, sigla='A', valor=-9.90, texto=TEXTO, dias=0, **vals):
        return self.criar_linha(sigla, valor=valor, texto=texto,
                                data=fields.Date.to_string(self.dia - timedelta(days=dias)), **vals)

    def salvar(self, vals, aplicar=False, chave=None, env=None):
        env = env or self.env
        previa = svc_regras.previa(env, vals)
        self.assertFalse(previa['erros'], previa['erros'])
        return svc_regras.salvar(env, vals, aplicar, chave or str(uuid.uuid4()), previa['token'])

    def env_operador(self, siglas=('A',)):
        usuario = self.criar_usuario('gzc_t11_op_%s' % ''.join(siglas).lower(),
                                     'gz_conciliacao.group_gzc_operador', siglas=siglas)
        ids = [self.empresas[s].id for s in siglas]
        return self.env(user=usuario, context=dict(self.env.context, allowed_company_ids=ids))

    # ---------------------------------------------------------------- preview
    def test_previa_historico_pendentes_conflitos(self):
        for conta in (self.despesa['A'], self.despesa['A'], self.receita_a):
            self.conciliar_linha(self.linha(dias=40), conta)
        # Outside the history window and of another direction: not counted.
        self.conciliar_linha(self.linha(dias=400), self.despesa['A'])
        self.conciliar_linha(self.linha(valor=9.90, dias=40), self.despesa['A'])
        pendente_1, pendente_2 = self.linha(), self.linha(dias=1)
        self.linha(texto='PIX ENVIADO JOAO DA SILVA')
        self.linha(sigla='C')  # another company: never seen
        Modelo = self.env['account.reconcile.model']
        existente = Modelo.create({
            'name': 'Tarifas antigas', 'company_id': self.empresas['A'].id,
            'match_label': 'contains', 'match_label_param': 'TARIFA',
            'line_ids': [Command.create({'account_id': self.despesa['A'].id})]})
        imposto = self.env['account.tax'].create({
            'name': 'Imposto T11', 'amount': 1.0, 'company_id': self.empresas['A'].id})
        com_imposto = Modelo.create({
            'name': 'Tarifa com imposto', 'company_id': self.empresas['A'].id,
            'match_label': 'contains', 'match_label_param': 'PACOTE',
            'line_ids': [Command.create({'account_id': self.despesa['A'].id,
                                         'tax_ids': [Command.set(imposto.ids)]})]})
        Modelo.sudo().create({
            'name': 'Tarifa C', 'company_id': self.empresas['C'].id,
            'match_label': 'contains', 'match_label_param': 'TARIFA',
            'line_ids': [Command.create({'account_id': self.despesa['C'].id})]})

        previa = svc_regras.previa(self.env, self.vals(linha_id=pendente_1.id))

        self.assertEqual(previa['erros'], [])
        self.assertFalse(previa['generica'])
        self.assertTrue(previa['casa_linha'])
        self.assertEqual((previa['historico']['total'], previa['historico']['iguais'],
                          previa['historico']['n_diferentes']), (3, 2, 1))
        diferente = previa['historico']['diferentes'][0]
        self.assertEqual([c['id'] for c in diferente['contas']], self.receita_a.ids)
        self.assertEqual(previa['pendentes']['total'], 2)
        self.assertEqual({a['id'] for a in previa['pendentes']['amostra']},
                         {pendente_1.id, pendente_2.id})
        self.assertEqual([c['regra_id'] for c in previa['conflitos']], existente.ids)
        self.assertEqual(previa['conflitos'][0]['linhas'], 5)
        self.assertTrue(previa['conflitos'][0]['vence'])
        self.assertEqual([c['regra_id'] for c in previa['regras_com_imposto']], com_imposto.ids)
        self.assertTrue(previa['avisos'])
        self.assertTrue(previa['token'])
        # Read only: nothing was created.
        self.assertFalse(Modelo.search([('name', '=', 'Tarifa')]))

    def test_previa_usa_o_avaliador_do_motor(self):
        """``not_contains``, amount and split follow motor.regras (no second logic)."""
        self.linha(valor=-9.90)
        self.linha(valor=-90.00)
        vals = self.vals(condicoes={'texto': TEXTO, 'sentido': 'saida',
                                    'valor': {'op': 'lower', 'max': 10.0}})
        self.assertEqual(svc_regras.previa(self.env, vals)['pendentes']['total'], 1)
        # A fixed split larger than the line never applies (rateio returns None).
        vals = self.vals(linha={'amount_type': 'fixed', 'amount_string': '50'})
        vals['acao']['linhas'].append({'account_id': self.receita_a.id})
        self.assertEqual(svc_regras.previa(self.env, vals)['pendentes']['total'], 1)

    # -------------------------------------------------------------- generic key
    def test_chave_generica_recusada(self):
        previa = svc_regras.previa(self.env, self.vals(texto='PIX ENVIADO'))
        self.assertTrue(previa['generica'])
        self.assertTrue(previa['erros'])
        self.assertIsNone(previa['token'])
        token, _exp = svc_regras.gerar_token(self.env, self.vals(texto='PIX ENVIADO'))
        with self.assertRaises(UserError):
            svc_regras.salvar(self.env, self.vals(texto='PIX ENVIADO'), False, 'k-gen', token)
        self.assertFalse(self.env['account.reconcile.model'].search([('gzc_chave', '=', 'k-gen')]))
        # The CNPJ identifies the counterparty: the same text is no longer generic.
        vals = self.vals(texto='PIX ENVIADO')
        vals['condicoes']['documento'] = CNPJ
        self.assertFalse(svc_regras.previa(self.env, vals)['generica'])

    def test_generica_unidade(self):
        self.assertTrue(svc_regras.generica('contains', 'PIX ENVIADO'))
        self.assertTrue(svc_regras.generica('contains', 'TED'))
        self.assertFalse(svc_regras.generica('contains', 'POSTO SAO JOSE'))
        self.assertTrue(svc_regras.generica('not_contains', 'POSTO SAO JOSE'))
        self.assertTrue(svc_regras.generica(None, ''))
        self.assertFalse(svc_regras.generica('match_regex', r'\bTARIFA|CESTA DE SERV'))
        self.assertTrue(svc_regras.generica('match_regex', r'TARIFA|PIX'))
        self.assertFalse(svc_regras.generica('contains', 'PIX', documento=CNPJ_LIMPO))
        self.assertFalse(svc_regras.generica('contains', 'PIX', partner_ids=[1]))

    # ------------------------------------------------------------------ taxes
    def test_regra_com_imposto_recusada_e_ignorada_pelo_motor(self):
        imposto = self.env['account.tax'].create({
            'name': 'Imposto T11b', 'amount': 2.0, 'company_id': self.empresas['A'].id})
        previa = svc_regras.previa(self.env, self.vals(linha={'tax_ids': imposto.ids}))
        self.assertTrue(previa['usa_imposto'])
        self.assertTrue(previa['erros'])
        self.assertIsNone(previa['token'])
        # An existing rule with taxes is flagged and never used by the engine.
        regra = self.env['account.reconcile.model'].create({
            'name': 'Com imposto', 'company_id': self.empresas['A'].id,
            'match_label': 'contains', 'match_label_param': 'TARIFA',
            'line_ids': [Command.create({'account_id': self.despesa['A'].id,
                                         'tax_ids': [Command.set(imposto.ids)]})]})
        self.assertTrue(regra.gzc_usa_imposto)
        linha = self.linha()
        svc_sugestoes.recalcular(self.env, linhas=linha)
        self.assertNotEqual(linha.gzc_sugestao_id.regra_id, regra)

    # ------------------------------------------------------------------ token
    def test_token_obrigatorio_e_dos_mesmos_vals(self):
        vals = self.vals()
        with self.assertRaises(UserError):
            svc_regras.salvar(self.env, vals, False, 'k1', None)
        token = svc_regras.previa(self.env, self.vals(texto='TARIFA CESTA'))['token']
        with self.assertRaises(UserError):
            svc_regras.salvar(self.env, vals, False, 'k1', token)
        token = svc_regras.previa(self.env, vals)['token']
        expira = int(token.split('.')[0])
        self.assertTrue(svc_regras.token_valido(self.env, vals, token))
        self.assertFalse(svc_regras.token_valido(self.env, vals, token, agora=expira + 1))
        self.assertFalse(svc_regras.token_valido(self.env, vals, token.replace('.', '.0', 1)))
        outro = self.env_operador()
        self.assertFalse(svc_regras.token_valido(outro, vals, token))
        self.assertFalse(self.env['account.reconcile.model'].search([('gzc_chave', '=', 'k1')]))
        res = svc_regras.salvar(self.env, vals, False, 'k1', token)
        self.assertEqual(len(res['regra_ids']), 1)

    # ------------------------------------------------------------ permissions
    def test_operador_nao_salva_automatica(self):
        env = self.env_operador()
        vals = self.vals(trigger='auto_reconcile')
        previa = svc_regras.previa(env, vals)
        self.assertTrue(previa['erros'])
        self.assertIsNone(previa['token'])
        token, _exp = svc_regras.gerar_token(env, vals)
        with self.assertRaises(AccessError):
            svc_regras.salvar(env, vals, False, 'k-auto', token)
        # A manual rule is fine for the Operator; the Manager may save the automated one.
        self.assertTrue(self.salvar(self.vals(), env=env)['regra_ids'])
        res = self.salvar(vals)
        regra = self.env['account.reconcile.model'].browse(res['regra_ids'])
        self.assertEqual(regra.trigger, 'auto_reconcile')

    # ------------------------------------------------------------ multicompany
    def test_uma_regra_por_empresa_conta_por_codigo(self):
        codigo_a = self.despesa['A'].with_company(self.empresas['A']).code
        codigo_b = self.despesa['B'].with_company(self.empresas['B']).code
        self.assertEqual(codigo_a, codigo_b)
        vals = self.vals(company_ids=[self.empresas['A'].id, self.empresas['B'].id])
        res = self.salvar(vals, chave='k-multi')
        regras = self.env['account.reconcile.model'].browse(res['regra_ids'])
        self.assertEqual(regras.company_id, self.empresas['A'] | self.empresas['B'])
        for regra in regras:
            conta = regra.line_ids.account_id
            self.assertEqual(conta.with_company(regra.company_id).code, codigo_a)
            self.assertTrue(conta.filtered_domain([('company_ids', 'in', regra.company_id.ids)]))
            self.assertEqual((regra.gzc_sentido, regra.gzc_destino, regra.trigger,
                              regra.match_label, regra.match_label_param),
                             ('saida', 'sugerir', 'manual', 'contains', TEXTO))
        # Idempotent per key.
        again = svc_regras.salvar(self.env, vals, False, 'k-multi', 'qualquer')
        self.assertEqual((sorted(again['regra_ids']), again['repetida']),
                         (sorted(res['regra_ids']), True))

    def test_conta_sem_codigo_na_outra_empresa(self):
        conta = self.env['account.account'].create({
            'name': 'Só na A', 'code': '999111', 'account_type': 'expense',
            'company_ids': [Command.set(self.empresas['A'].ids)]})
        vals = self.vals(company_ids=[self.empresas['A'].id, self.empresas['C'].id],
                         linha={'account_id': conta.id})
        previa = svc_regras.previa(self.env, vals)
        self.assertTrue(any('999111' in e for e in previa['erros']))
        self.assertIsNone(previa['token'])

    def test_isolamento_multiempresa(self):
        env = self.env_operador(('A',))
        vals = self.vals(company_ids=[self.empresas['A'].id, self.empresas['B'].id])
        with self.assertRaises(AccessError):
            svc_regras.previa(env, vals)
        linha_b = self.linha('B')
        with self.assertRaises(AccessError):
            svc_regras.previa(env, self.vals(linha_id=linha_b.id))
        # The preview of A never counts lines of B.
        self.linha('B')
        self.linha('A')
        previa = svc_regras.previa(env, self.vals())
        self.assertEqual(previa['pendentes']['total'], 1)
        self.assertEqual({a['empresa']['id'] for a in previa['pendentes']['amostra']},
                         {self.empresas['A'].id})

    # ------------------------------------------- pending, applier, native stat
    def test_aplicar_pendentes_reconcile_model_id_e_stat(self):
        linha = self.linha()
        res = self.salvar(self.vals(), aplicar=True)
        regra = self.env['account.reconcile.model'].browse(res['regra_ids'])
        self.assertEqual(res['aplicadas'], 1)
        sugestao = linha.gzc_sugestao_id
        self.assertEqual((sugestao.regra_id, sugestao.acao, sugestao.exibicao),
                         (regra, 'lancar', 'confira'))
        aplicador.aplicar(self.env, linha, {
            'acao': 'lancar', 'sugestao_impressao': sugestao.impressao,
            'rateio': [{'account_id': self.despesa['A'].id, 'valor': 9.90}]}, 'k-aplicar')
        self.assertTrue(linha.is_reconciled)
        geradas = linha.move_id.line_ids.filtered(lambda l: l.account_id == self.despesa['A'])
        self.assertEqual(geradas.reconcile_model_id, regra)
        acao = regra.action_reconcile_stat()
        self.assertIn(linha.move_id.id, acao['domain'][0][2])
        regra.invalidate_recordset(['gzc_disparos_30d'])
        self.assertEqual(regra.gzc_disparos_30d, 1)

    def test_guarda_titulo_aberto(self):
        """Rule posting with partner P while P has an open bill of the same amount → Attention."""
        self.titulo('A', 50.0, tipo='in_invoice', data=self.dia)
        linha = self.linha(valor=-50.0, texto='PAGAMENTO ALFA SERVICOS')
        vals = self.vals(texto='ALFA SERVICOS', linha={'partner_id': self.parceiro.id})
        self.salvar(vals, aplicar=True)
        self.assertEqual(linha.gzc_sugestao_id.exibicao, 'atencao')

    def test_documento_e_condicao(self):
        regra = self.env['account.reconcile.model'].create({
            'name': 'So CNPJ', 'company_id': self.empresas['A'].id, 'gzc_documento': CNPJ,
            'line_ids': [Command.create({'account_id': self.despesa['A'].id})]})
        self.assertTrue(regra.can_be_proposed)
        self.assertIn(regra.id, [r.id for r in svc_contexto.regras_empresa(
            self.env, self.empresas['A'])])

    # ------------------------------------------------------ ready-made rules
    def test_regras_br(self):
        company = self.empresas['A']
        codigo = self.despesa['A'].with_company(company).code
        self.env['ir.config_parameter'].sudo().set_param(
            'gz_conciliacao.regras_br.tarifa', 'NAO-EXISTE,%s' % codigo)
        settings = self.env['res.config.settings'].with_company(company).create({})
        acao = settings.action_gzc_ativar_regras_br()
        self.assertEqual(acao['tag'], 'display_notification')
        self.assertEqual(acao['params']['type'], 'warning')  # the other codes do not exist here
        regras = self.env['account.reconcile.model'].search(
            [('gzc_chave', '=like', svc_regras.PREFIXO_BR + '%')])
        self.assertEqual(regras.mapped('gzc_chave'), ['regra_br:tarifa'])
        self.assertEqual((regras.company_id, regras.trigger, regras.gzc_destino,
                          regras.gzc_sentido, regras.gzc_usa_imposto, regras.line_ids.account_id),
                         (company, 'manual', 'sugerir', 'saida', False, self.despesa['A']))
        resultado = svc_regras.ativar_regras_br(self.env, company)
        self.assertEqual(len(resultado['existentes']), 1)
        self.assertFalse(resultado['criadas'])
        self.assertEqual(len(resultado['puladas']), len(svc_regras.REGRAS_BR) - 1)
        # The engine uses it: a bank fee line gets the rule as a suggestion.
        linha = self.linha(texto='TARIFA BANCARIA CESTA')
        svc_sugestoes.recalcular(self.env, linhas=linha)
        self.assertEqual(linha.gzc_sugestao_id.regra_id, regras)
        # Never in another company.
        self.assertFalse(self.env['account.reconcile.model'].sudo().search(
            [('gzc_chave', '=like', 'regra_br:%'), ('company_id', '!=', company.id)]))
