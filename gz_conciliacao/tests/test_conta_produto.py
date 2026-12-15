# -*- coding: utf-8 -*-
"""Product x account on the "Post" tab, and technical accounts out of categories/learning.

Reported in production (12/10/2026): on the Post tab the product (management report) and the
account (accounting) were independent — "Cheques pre-datados a receber" + product "[CLT] FGTS"
was accepted silently — and the usual categories offered "Conta transitoria do banco" and
"Pagamentos pendentes" (bank suspense / outstanding payments), which are plumbing accounts.
"""
from datetime import date

from odoo.tests import tagged

from odoo.addons.gz_conciliacao.hooks import revogar_padroes_tecnicos
from odoo.addons.gz_conciliacao.services import aprendizado, contas, contexto

from .test_api import ApiCommon


@tagged('post_install', '-at_install', 'gzc')
class TestContaProduto(ApiCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        A = cls.empresas['A']
        Conta = cls.env['account.account']
        cls.conta_fgts = Conta.create({
            'code': '3.9.9.01', 'name': 'Encargos FGTS', 'account_type': 'expense',
            'company_ids': [A.id]})
        cls.conta_receita_fgts = Conta.create({
            'code': '4.9.9.01', 'name': 'Recuperacao FGTS', 'account_type': 'income',
            'company_ids': [A.id]})
        cls.conta_cheques = Conta.create({
            'code': '1.9.9.01', 'name': 'Cheques pre-datados a receber',
            'account_type': 'asset_current', 'company_ids': [A.id]})
        cls.pendentes = Conta.create({
            'code': '1.9.9.05', 'name': 'Pagamentos pendentes', 'account_type': 'asset_current',
            'reconcile': True, 'company_ids': [A.id]})
        banco = cls.dados['A']['default_journal_bank']
        banco.outbound_payment_method_line_ids[:1].payment_account_id = cls.pendentes
        cls.fgts = cls.env['product.product'].with_company(A).create({
            'name': '[CLT] Encargos Sociais - FGTS',
            'property_account_expense_id': cls.conta_fgts.id,
            'property_account_income_id': cls.conta_receita_fgts.id,
        })

    # ------------------------------------------------------------ technical accounts
    def test_contas_tecnicas(self):
        A = self.empresas['A']
        banco = self.dados['A']['default_journal_bank']
        tecnicas = contas.contas_tecnicas(self.env, A)
        self.assertIn(banco.suspense_account_id, tecnicas)
        self.assertIn(self.pendentes, tecnicas, "outstanding account of a payment method line")
        if A.transfer_account_id:
            self.assertIn(A.transfer_account_id, tecnicas)
        self.assertNotIn(self.dados['A']['default_account_expense'], tecnicas)
        self.assertNotIn(self.conta_fgts, tecnicas)

    def test_categorias_habituais_sem_contas_tecnicas(self):
        """Lines matched on the outstanding account must not make it a "usual category"."""
        despesa = self.dados['A']['default_account_expense']
        for i in range(3):
            self.conciliar_linha(self.criar_linha('A', valor=-50.0 - i, texto='PIX ENVIADO X %s' % i),
                                 conta=self.pendentes)
        self.conciliar_linha(self.criar_linha('A', valor=-20.0, texto='TARIFA'), conta=despesa)
        cats = contexto._categorias_habituais(self.empresas['A'], date(2026, 10, 12))
        self.assertIn(despesa.id, cats['categorias_saida'])
        self.assertNotIn(self.pendentes.id, cats['categorias_saida'])

    def test_aprendizado_nao_aprende_conta_tecnica(self):
        """Rebuilding the learning from history skips lines posted on an outstanding account."""
        for i in range(3):
            self.conciliar_linha(
                self.criar_linha('A', valor=-80.0, data='2026-09-1%s' % i,
                                 texto='PIX ENVIADO POSTO SAO JOSE'),
                conta=self.pendentes)
        aprendizado.reconstruir(self.env, self.empresas['A'], meses=12)
        padroes = self.env['gzc.padrao'].sudo().search([
            ('company_id', '=', self.empresas['A'].id), ('tipo', '=', 'classificacao'),
            ('destino_account_id', '=', self.pendentes.id)])
        self.assertFalse(padroes)

    def test_migracao_revoga_padroes_em_conta_tecnica(self):
        Padrao = self.env['gzc.padrao'].sudo()
        base = {'company_id': self.empresas['A'].id, 'sentido': 'saida', 'tipo': 'classificacao',
                'tipo_chave': 'texto'}
        ruim = Padrao.create(dict(base, chave='POSTO SAO JOSE', destino_account_id=self.pendentes.id))
        bom = Padrao.create(dict(base, chave='PADARIA CENTRAL',
                                 destino_account_id=self.dados['A']['default_account_expense'].id))
        self.assertEqual(revogar_padroes_tecnicos(self.env), 1)
        self.assertEqual(ruim.estado, 'revogado')
        self.assertEqual(bom.estado, 'ativo')
        self.assertEqual(revogar_padroes_tecnicos(self.env), 0, "idempotent")

    # ----------------------------------------------------------------- product account
    def test_api_conta_do_produto_por_sentido(self):
        api = self.api(self.operador)
        saida = self.criar_linha('A', valor=-2480.19, texto='PIX ENVIADO DAFNI')
        entrada = self.criar_linha('A', valor=150.0, texto='PIX RECEBIDO ESTORNO FGTS')
        self.assertEqual(api.conta_produto(saida.id, self.fgts.id)['id'], self.conta_fgts.id)
        self.assertEqual(api.conta_produto(entrada.id, self.fgts.id)['id'],
                         self.conta_receita_fgts.id)
        self.assertEqual(api.conta_produto(saida.id, self.fgts.id)['codigo'], '3.9.9.01')
        self.assertFalse(api.conta_produto(saida.id, 0))

    def test_lancar_conta_diferente_do_produto_vai_para_revisao(self):
        api = self.api(self.operador)
        linha = self.criar_linha('A', valor=-300.0, texto='PIX ENVIADO DAFNI')
        api.aplicar(linha.id, {'acao': 'lancar', 'rateio': [
            {'account_id': self.conta_cheques.id, 'valor': 300.0, 'product_id': self.fgts.id}]}, 'k1')
        decisao = self.env['gzc.decisao'].sudo().search([('statement_line_id', '=', linha.id)])
        self.assertTrue(decisao.revisar)
        self.assertIn('FGTS', decisao.motivo_revisar)

    def test_lancar_conta_do_produto_nao_vai_para_revisao(self):
        api = self.api(self.operador)
        linha = self.criar_linha('A', valor=-300.0, texto='PIX ENVIADO DAFNI')
        api.aplicar(linha.id, {'acao': 'lancar', 'rateio': [
            {'account_id': self.conta_fgts.id, 'valor': 300.0, 'product_id': self.fgts.id}]}, 'k2')
        decisao = self.env['gzc.decisao'].sudo().search([('statement_line_id', '=', linha.id)])
        self.assertFalse(decisao.revisar)
