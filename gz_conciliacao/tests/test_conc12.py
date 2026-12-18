# -*- coding: utf-8 -*-
"""CONC12 — deliveries 1 and 2 of the reconciliation proposal (15/12/2026).

Delivery 1: the common case fills itself (product from the account, the bank as partner of
fees/IOF/interest), the Complete queue, the preview "what will be booked", the Done tab with
what was booked, the closing policy and the refusal to delete a bank line with decisions.
Delivery 2: Correct (in place or undo + redo), Undo with one button (back to the previous
version), Redo, the timeline and the authorship rule on the branch's day.

Every test here fails on ``main`` (the code before CONC12): see CONC12_relatorio.md.
"""

from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from freezegun import freeze_time

from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import aplicador, aprendizado, versoes

from .test_aplicador import AplicadorCommon


class Conc12Common(AplicadorCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        A = cls.empresas['A']
        Conta = cls.env['account.account'].sudo()
        cls.conta_energia = Conta.create({
            'code': '3.99.10', 'name': 'Energy', 'account_type': 'expense',
            'company_ids': [Command.set(A.ids)]})
        cls.conta_aluguel = Conta.create({
            'code': '3.99.11', 'name': 'Rent', 'account_type': 'expense',
            'company_ids': [Command.set(A.ids)]})
        cls.conta_sem = Conta.create({
            'code': '3.99.12', 'name': 'Misc', 'account_type': 'expense',
            'company_ids': [Command.set(A.ids)]})
        Produto = cls.env['product.product'].sudo().with_company(A)
        cls.prod_energia = Produto.create({'name': '[ENE] Energy', 'type': 'service',
                                           'property_account_expense_id': cls.conta_energia.id})
        cls.prod_aluguel = Produto.create({'name': '[ALU] Rent', 'type': 'service',
                                           'property_account_expense_id': cls.conta_aluguel.id})
        cls.prod_tarifa = Produto.create({'name': '[TAR] Bank fees', 'type': 'service',
                                          'property_account_expense_id':
                                              cls.contas['A']['tarifa'].id})
        cls.banco = cls.env['res.partner'].sudo().create({'name': 'BANCO TESTE S.A.',
                                                          'is_company': True})
        cls.fornecedor = cls.env['res.partner'].sudo().create({'name': 'Energy Co'})
        cls.journal = cls.dados['A']['default_journal_bank']
        cls.journal.sudo().gzc_parceiro_banco_id = cls.banco
        cls.operador = cls.criar_usuario('gzc_c12_op', 'gz_conciliacao.group_gzc_operador')
        cls.operador2 = cls.criar_usuario('gzc_c12_op2', 'gz_conciliacao.group_gzc_operador')

    def lancar(self, linha, conta, env=None, **item):
        return self.aplicar(linha, {'acao': 'lancar', 'rateio': [
            dict({'account_id': conta.id, 'valor': abs(linha.amount)}, **item)]}, env=env)

    def natureza(self, linha):
        linha.invalidate_recordset()
        return linha.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == 'expense')

    def api(self, user=None):
        return self.env(user=user or self.env.user)['gzc.api']


@tagged('post_install', '-at_install')
class TestConc12Entrega1(Conc12Common):

    # --- "Já": a bank line with decisions is never deleted --------------------------------
    def test_apagar_linha_com_decisao_recusado(self):
        linha = self.criar_linha(valor=-50.0, texto='ENERGIA')
        self.lancar(linha, self.conta_energia)
        aplicador.desfazer(self.env, linha, 'errei', self.chave())
        self.assertFalse(linha.is_reconciled)
        with self.assertRaisesRegex(UserError, 'cannot be deleted.*reconciliation decision'):
            linha.sudo().unlink()
        self.assertTrue(linha.exists())
        sem = self.criar_linha(valor=-5.0)
        sem.sudo().unlink()   # no decision: deletion still allowed

    # --- the common case fills itself ---------------------------------------------------
    def test_produto_vem_da_conta(self):
        linha = self.criar_linha(valor=-80.0, texto='PIX CELESC')
        self.lancar(linha, self.conta_energia, partner_id=self.fornecedor.id)
        self.assertEqual(self.natureza(linha).product_id, self.prod_energia)

    def test_produto_ambiguo_nao_e_adivinhado(self):
        outro = self.env['product.product'].sudo().with_company(self.empresas['A']).create(
            {'name': 'Energy 2', 'property_account_expense_id': self.conta_energia.id})
        self.assertTrue(outro)
        linha = self.criar_linha(valor=-80.0, texto='PIX CELESC')
        self.lancar(linha, self.conta_energia, partner_id=self.fornecedor.id)
        self.assertFalse(self.natureza(linha).product_id)

    def test_tarifa_leva_o_banco_como_parceiro(self):
        linha = self.criar_linha(valor=-12.5, texto='TARIFA PACOTE SERVICOS')
        self.lancar(linha, self.contas['A']['tarifa'])
        nat = self.natureza(linha)
        self.assertEqual(nat.partner_id, self.banco)
        self.assertEqual(nat.product_id, self.prod_tarifa)
        self.assertEqual(linha.partner_id, self.banco, "the bank leg too (Playbook 11)")

    def test_tarifa_da_regra_br_leva_o_banco(self):
        conta_regra = self.env['account.account'].sudo().create({
            'code': '3.99.20', 'name': 'Bank charges (rule)', 'account_type': 'expense',
            'company_ids': [Command.set(self.empresas['A'].ids)]})
        self.env['account.reconcile.model'].sudo().create({
            'name': 'IOF', 'company_id': self.empresas['A'].id, 'gzc_chave': 'regra_br:iof',
            'trigger': 'manual', 'match_label': 'match_regex', 'match_label_param': 'IOF',
            'line_ids': [Command.create({'account_id': conta_regra.id, 'amount_type': 'percentage',
                                         'amount_string': '100'})]})
        linha = self.criar_linha(valor=-3.0, texto='IOF')
        self.lancar(linha, conta_regra)
        self.assertEqual(self.natureza(linha).partner_id, self.banco)

    def test_despesa_comum_nao_leva_o_banco(self):
        linha = self.criar_linha(valor=-80.0, texto='PIX X')
        self.lancar(linha, self.conta_aluguel)
        self.assertFalse(self.natureza(linha).partner_id)

    def test_diferenca_baixada_ganha_produto_da_conta(self):
        titulo = self.titulo(100.0, 'pagar')
        linha = self.criar_linha(valor=-101.0)
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids,
                             'justificativa': 'tarifa do boleto',
                             'diferenca': {'modo': 'baixar',
                                           'account_id': self.contas['A']['tarifa'].id}})
        dif = linha.move_id.line_ids.filtered(lambda l: l.account_id == self.contas['A']['tarifa'])
        self.assertEqual(dif.product_id, self.prod_tarifa)

    # --- preview "what will be booked" ---------------------------------------------------
    def test_previa_mostra_produto_parceiro_e_falta(self):
        linha = self.criar_linha(valor=-12.5, texto='TARIFA')
        res = self.api().simular(linha.id, {'acao': 'lancar', 'rateio': [
            {'account_id': self.contas['A']['tarifa'].id, 'valor': 12.5}]})
        self.assertTrue(res['ok'])
        nat = [l for l in res['linhas_lancamento'] if l['natureza']]
        self.assertEqual(nat[0]['produto'], self.prod_tarifa.display_name)
        self.assertEqual(nat[0]['parceiro'], self.banco.name)
        self.assertEqual(res['linhas_lancamento'][0]['parceiro'], self.banco.name)
        sem = self.criar_linha(valor=-9.0, texto='PIX Y')
        res = self.api().simular(sem.id, {'acao': 'lancar', 'rateio': [
            {'account_id': self.conta_sem.id, 'valor': 9.0}]})
        nat = [l for l in res['linhas_lancamento'] if l['natureza']]
        self.assertEqual(sorted(nat[0]['falta']), ['parceiro', 'produto'])
        self.assertTrue(any('Complete' in a for a in res['avisos']))

    # --- Complete queue --------------------------------------------------------------------
    def test_fila_completar_e_lote(self):
        a = self.criar_linha(valor=-40.0, texto='DIVERSOS')
        self.lancar(a, self.conta_sem)
        b = self.criar_linha(valor=-80.0, texto='CELESC')
        self.lancar(b, self.conta_energia, partner_id=self.fornecedor.id)
        api = self.api(self.operador)
        fila = api.fila({'aba': 'completar'})
        ids = [l['id'] for l in fila['linhas']]
        self.assertIn(a.id, ids)
        self.assertNotIn(b.id, ids, "complete line is not in the queue")
        self.assertGreaterEqual(fila['contadores']['completar'], 1)
        # A product posting to another account is never forced; the blank partner is filled.
        res = api.completar_lote([a.id], 'k-c1', product_id=self.prod_energia.id,
                                 partner_id=self.fornecedor.id)
        nat = self.natureza(a)
        self.assertFalse(nat.product_id)
        self.assertEqual(nat.partner_id, self.fornecedor)
        self.assertIn(a.id, res['feitas'])
        # Common case: once the catalogue has the product of the account, it fills itself.
        prod_misc = self.env['product.product'].sudo().with_company(self.empresas['A']).create(
            {'name': '[DIV] Misc', 'property_account_expense_id': self.conta_sem.id})
        res = api.completar_lote([a.id], 'k-c2')
        self.assertEqual(self.natureza(a).product_id, prod_misc)
        self.assertNotIn(a.id, [l['id'] for l in api.fila({'aba': 'completar'})['linhas']])
        versao = aplicador._ultima_decisao_efetiva(self.env, a)
        self.assertEqual(versao.resultado, 'corrigida')
        self.assertEqual(versao.user_id, self.operador)

    def test_feitas_mostra_o_que_foi_gravado(self):
        linha = self.criar_linha(valor=-80.0, texto='CELESC')
        self.lancar(linha, self.conta_energia, partner_id=self.fornecedor.id,
                    env=self.env(user=self.operador))
        det = self.api(self.operador).detalhe(linha.id)
        feita = det['feita']
        self.assertEqual(feita['quem'], self.operador.name)
        self.assertEqual(feita['canal'], 'Screen')
        nat = [l for l in feita['gravado']['linhas'] if l['natureza']]
        self.assertEqual(nat[0]['produto'], self.prod_energia.display_name)
        self.assertEqual(nat[0]['parceiro'], self.fornecedor.display_name)
        self.assertIn('Energy', nat[0]['conta'])
        self.assertTrue(feita['pode_corrigir'])
        self.assertEqual(len(feita['motivos']), 4)
        self.assertEqual(len(feita['versoes']), 1)

    def test_verificacao_do_fechamento(self):
        a = self.criar_linha(valor=-40.0, texto='ALUGUEL', data='2026-09-10')
        self.lancar(a, self.conta_aluguel)
        A = self.empresas['A']
        item = versoes.verificacao_fechamento(self.env, A, fields.Date.to_date('2026-09-01'),
                                              fields.Date.to_date('2026-09-30'))
        self.assertEqual(item['quantidade'], 1)
        self.assertFalse(item['bloqueante'])
        A.sudo().gzc_completar_para_fechar = True
        item = versoes.verificacao_fechamento(self.env, A, fields.Date.to_date('2026-09-01'),
                                              fields.Date.to_date('2026-09-30'))
        self.assertTrue(item['bloqueante'])


@tagged('post_install', '-at_install')
class TestConc12ContaAPagar(Conc12Common):
    """The 20's defect "bill left open after match/undo": checked on the 19."""

    def conta(self):
        bill = self.init_invoice('in_invoice', partner=self.fornecedor, amounts=[100.0],
                                 taxes=[], invoice_date='2026-09-01', post=True)
        return bill, bill.line_ids.filtered(lambda l: l.account_id.account_type ==
                                            'liability_payable')

    def test_casar_desfazer_refazer_reabre_e_quita(self):
        bill, pagar = self.conta()
        linha = self.criar_linha(valor=-100.0, texto='PIX ENERGY CO')
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': pagar.ids})
        bill.invalidate_recordset()
        self.assertIn(bill.payment_state, ('paid', 'in_payment'))
        res = aplicador.desfazer(self.env, linha, 'titulo', self.chave())
        bill.invalidate_recordset()
        self.assertEqual(bill.payment_state, 'not_paid', "undo reopens the bill")
        self.assertAlmostEqual(bill.amount_residual, 100.0, 2)
        versoes.refazer(self.env, self.env['gzc.decisao'].browse(res['decisao_ids'][0]),
                        self.chave())
        bill.invalidate_recordset()
        self.assertIn(bill.payment_state, ('paid', 'in_payment'), "redo settles it again")

    def test_corrigir_diferenca_em_ciclo_mantem_conta_quitada(self):
        bill, pagar = self.conta()
        linha = self.criar_linha(valor=-101.0)
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': pagar.ids,
                             'justificativa': 'tarifa do boleto',
                             'diferenca': {'modo': 'baixar',
                                           'account_id': self.contas['A']['tarifa'].id}})
        self.journal.sudo().restrict_mode_hash_table = True   # forces undo + redo
        dif = linha.move_id.line_ids.filtered(lambda l: l.account_id == self.contas['A']['tarifa'])
        nome = linha.move_id.name
        res = versoes.corrigir(self.env, linha, [{'aml_id': dif.id, 'account_id':
                                                  self.contas['A']['juros_pagos'].id,
                                                  'product_id': False}],
                               'conta', self.chave())
        self.assertEqual(res['caminho'], 'ciclo')
        bill.invalidate_recordset()
        self.assertIn(bill.payment_state, ('paid', 'in_payment'))
        self.assert_move_integro(linha)
        self.assertEqual(linha.move_id.name, nome, "same entry, same number")
        self.assertTrue(self.linhas_na_conta(linha, self.contas['A']['juros_pagos']))


@tagged('post_install', '-at_install')
class TestConc12Corrigir(Conc12Common):

    def test_corrigir_no_lugar(self):
        linha = self.criar_linha(valor=-80.0, texto='CELESC')
        self.lancar(linha, self.conta_energia, partner_id=self.fornecedor.id)
        nat = self.natureza(linha)
        nome, aml_id = linha.move_id.name, nat.id
        api = self.api()
        previa = api.corrigir_previa(linha.id, [{'aml_id': nat.id,
                                                 'account_id': self.conta_aluguel.id,
                                                 'product_id': self.prod_aluguel.id}])
        self.assertTrue(previa['ok'])
        self.assertEqual(previa['caminho'], 'no_lugar')
        depois = [l for l in previa['depois']['linhas'] if l['mudou']][0]
        self.assertIn('Rent', depois['conta'])
        self.assertTrue(self.natureza(linha).account_id == self.conta_energia, "preview writes nothing")
        res = api.corrigir(linha.id, [{'aml_id': nat.id, 'account_id': self.conta_aluguel.id,
                                       'product_id': self.prod_aluguel.id}], 'conta', 'k-1')
        self.assertEqual(res['caminho'], 'no_lugar')
        nat = self.natureza(linha)
        self.assertEqual(nat.id, aml_id, "same line, changed in place")
        self.assertEqual(nat.account_id, self.conta_aluguel)
        self.assertEqual(nat.product_id, self.prod_aluguel)
        self.assertEqual(linha.move_id.name, nome)
        self.assert_move_integro(linha)
        decisao = self.env['gzc.decisao'].browse(res['decisao_id'])
        self.assertEqual(decisao.resultado, 'corrigida')
        self.assertTrue(decisao.decisao_anterior_id)
        self.assertIn('Energy', str(decisao.rateio_json['antes']))
        nota = linha.move_id.message_ids.filtered(lambda m: 'Correction by' in (m.body or ''))
        self.assertTrue(nota, "correction note on the chatter")
        self.assertIn('Energy', nota[0].body)
        self.assertIn('Rent', nota[0].body)
        # same key → nothing new
        again = api.corrigir(linha.id, [{'aml_id': nat.id, 'name': 'x'}], 'conta', 'k-1')
        self.assertTrue(again['repetida'])

    def test_corrigir_com_hash_recusado(self):
        linha = self.criar_linha(valor=-80.0)
        self.lancar(linha, self.conta_energia)
        self.env.cr.execute("UPDATE account_move SET inalterable_hash = 'x' WHERE id = %s",
                            (linha.move_id.id,))
        linha.move_id.invalidate_recordset()
        with self.assertRaisesRegex(UserError, 'inalterability hash'):
            versoes.corrigir(self.env, linha, [{'aml_id': self.natureza(linha).id,
                                                'account_id': self.conta_aluguel.id}],
                             'conta', self.chave())

    def test_corrigir_transferencia_recusado(self):
        la = self.criar_linha(valor=-500.0)
        self.aplicar(la, {'acao': 'transferir',
                          'journal_destino_id': self.dados['A']['default_journal_cash'].id})
        previa = self.api().corrigir_previa(la.id, [{'aml_id': 1, 'name': 'x'}])
        self.assertFalse(previa['ok'])
        self.assertTrue(previa['bloqueios'])

    def test_corrigir_conta_de_passagem_recusado(self):
        linha = self.criar_linha(valor=-80.0)
        self.lancar(linha, self.conta_energia)
        with self.assertRaisesRegex(UserError, 'cannot move the line there'):
            versoes.corrigir(self.env, linha, [{'aml_id': self.natureza(linha).id,
                                                'account_id': self.dados['A'][
                                                    'default_account_payable'].id}],
                             'conta', self.chave())

    def test_corrigir_periodo_bloqueado(self):
        linha = self.criar_linha(valor=-80.0, data='2026-09-10')
        self.lancar(linha, self.conta_energia)
        self.bloquear(self.empresas['A'], '2026-09-30')
        with self.assertRaisesRegex(UserError, 'locked period'):
            versoes.corrigir(self.env, linha, [{'aml_id': self.natureza(linha).id,
                                                'account_id': self.conta_aluguel.id}],
                             'conta', self.chave())

    def test_desfazer_um_botao_volta_versao_e_depois_pendentes(self):
        linha = self.criar_linha(valor=-80.0, texto='CELESC')
        self.lancar(linha, self.conta_energia, partner_id=self.fornecedor.id)
        nat = self.natureza(linha)
        versoes.corrigir(self.env, linha, [{'aml_id': nat.id, 'account_id': self.conta_aluguel.id,
                                            'product_id': self.prod_aluguel.id}],
                         'conta', self.chave())
        res = self.api().desfazer([linha.id], 'conta', 'k-d1')
        self.assertEqual(res['feitas'], [linha.id])
        linha.invalidate_recordset()
        self.assertTrue(linha.is_reconciled, "undoing a correction keeps the line reconciled")
        nat = self.natureza(linha)
        self.assertEqual(nat.account_id, self.conta_energia, "back to the previous version")
        self.assertEqual(nat.product_id, self.prod_energia)
        tempo = versoes.linha_do_tempo(self.env, linha)
        self.assertEqual([t['resultado'] for t in tempo], ['manual', 'corrigida', 'desfeita'])
        self.assertEqual([t['desfeita'] for t in tempo], [False, True, False])
        self.assertTrue(tempo[0]['vigente'])
        res = self.api().desfazer([linha.id], 'conta', 'k-d2')
        linha.invalidate_recordset()
        self.assertFalse(linha.is_reconciled, "second undo: back to To reconcile")
        self.assertEqual(linha.gzc_estado, 'pendente')

    def test_refazer_correcao(self):
        linha = self.criar_linha(valor=-80.0, texto='CELESC')
        self.lancar(linha, self.conta_energia)
        nat = self.natureza(linha)
        versoes.corrigir(self.env, linha, [{'aml_id': nat.id, 'account_id': self.conta_aluguel.id}],
                         'conta', self.chave())
        res = self.api().desfazer([linha.id], 'conta', 'k-r1')
        self.assertEqual(self.natureza(linha).account_id, self.conta_energia)
        refeito = self.api().refazer(res['decisao_ids'][0], 'k-r2')
        self.assertTrue(refeito['ok'])
        self.assertEqual(self.natureza(linha).account_id, self.conta_aluguel)
        # Redo of someone else's undo is refused.
        res = self.api().desfazer([linha.id], 'conta', 'k-r3')
        with self.assertRaisesRegex(UserError, 'right after your own undo'):
            self.api(self.operador).refazer(res['decisao_ids'][0], 'k-r4')


@tagged('post_install', '-at_install')
class TestConc12Autoria(Conc12Common):

    def test_operador_so_o_proprio_e_recusa_diz_quem(self):
        linha = self.criar_linha(valor=-80.0)
        self.lancar(linha, self.conta_energia, env=self.env(user=self.operador))
        nat = self.natureza(linha)
        with self.assertRaisesRegex(AccessError, r'gzc_c12_op.*did it on'):
            versoes.corrigir(self.env(user=self.operador2), linha.with_user(self.operador2),
                             [{'aml_id': nat.id, 'account_id': self.conta_aluguel.id}],
                             'conta', self.chave())
        res = aplicador.desfazer(self.env(user=self.operador2), linha.with_user(self.operador2),
                                 'conta', self.chave())
        self.assertIn('did it on', res['recusadas'][0]['motivo'])
        # The author corrects their own of the day with one tap.
        versoes.corrigir(self.env(user=self.operador), linha.with_user(self.operador),
                         [{'aml_id': nat.id, 'account_id': self.conta_aluguel.id}],
                         'conta', self.chave())

    def test_gestor_em_obra_alheia_precisa_de_texto(self):
        linha = self.criar_linha(valor=-80.0)
        self.lancar(linha, self.conta_energia, env=self.env(user=self.operador))
        nat = self.natureza(linha)
        with self.assertRaisesRegex(UserError, 'write in a few words'):
            versoes.corrigir(self.env, linha, [{'aml_id': nat.id,
                                                'account_id': self.conta_aluguel.id}],
                             'conta', self.chave())
        res = aplicador.desfazer(self.env, linha, 'conta', self.chave())
        self.assertIn('write in a few words', res['recusadas'][0]['motivo'])
        versoes.corrigir(self.env, linha, [{'aml_id': nat.id, 'account_id': self.conta_aluguel.id}],
                         'conta', self.chave(), texto='conta da filial errada')
        self.assertEqual(self.natureza(linha).account_id, self.conta_aluguel)

    def test_dia_e_o_da_filial_nao_o_do_navegador(self):
        """Finding 10: reconciled at 23:30 in São Paulo (02:30 UTC of the next day); at 09:00 of
        the next day in São Paulo, an Operator whose browser is in UTC still sees "today"."""
        self.operador.sudo().tz = 'UTC'
        linha = self.criar_linha(valor=-80.0)
        self.lancar(linha, self.conta_energia, env=self.env(user=self.operador))
        decisao = aplicador._ultima_decisao_efetiva(self.env, linha)
        self.env.cr.execute("UPDATE gzc_decisao SET create_date = %s WHERE id = %s",
                            ('2026-12-15 02:30:00', decisao.id))
        decisao.invalidate_recordset()
        with freeze_time('2026-12-15 12:00:00'):
            res = aplicador.desfazer(self.env(user=self.operador), linha.with_user(self.operador),
                                     'conta', self.chave())
        self.assertEqual(res['feitas'], [], "another day in the branch: only a Manager")
        self.assertIn('14/12/2026 23:30', res['recusadas'][0]['motivo'])
        with freeze_time('2026-12-15 02:45:00'):
            res = aplicador.desfazer(self.env(user=self.operador), linha.with_user(self.operador),
                                     'conta', self.chave())
        self.assertEqual(res['feitas'], linha.ids, "same day in the branch")


@tagged('post_install', '-at_install')
class TestConc12Revisao(Conc12Common):
    """Independent review of CONC12, round 1 (REVISAO_CONC12.md): every test fails on a4943c4."""

    def _decisoes(self, linha):
        return self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)])

    # --- BUG-2: Complete never drops the taxes of the base line --------------------------
    def test_bug2_completar_preserva_impostos(self):
        linha = self.criar_linha(valor=-40.0, texto='DIVERSOS')
        self.lancar(linha, self.conta_sem)
        nat = self.natureza(linha)
        imposto = self.company_data['default_tax_purchase']
        # A bank entry whose base line carries a tax (native rule or a hand edit).
        self.env.cr.execute(
            "INSERT INTO account_move_line_account_tax_rel (account_move_line_id, account_tax_id)"
            " VALUES (%s, %s)", (nat.id, imposto.id))
        nat.invalidate_recordset(['tax_ids'])
        self.assertEqual(nat.tax_ids, imposto)
        prod_misc = self.env['product.product'].sudo().with_company(self.empresas['A']).create(
            {'name': '[DIV] Misc', 'property_account_expense_id': self.conta_sem.id})
        res = self.api().completar_lote([linha.id], self.chave(), partner_id=self.fornecedor.id)
        self.assertIn(linha.id, res['feitas'])
        nat = self.natureza(linha)
        self.assertEqual(nat.product_id, prod_misc)
        self.assertEqual(nat.tax_ids, imposto, "the base keeps its tax")

    # --- BUG-3: undo refuses when the previous version can no longer be written ----------
    def test_bug3_desfazer_sem_versao_gravavel_recusa(self):
        linha = self.criar_linha(valor=-80.0, texto='CELESC')
        self.lancar(linha, self.conta_energia)
        nat = self.natureza(linha)
        versoes.corrigir(self.env, linha, [{'aml_id': nat.id, 'account_id': self.conta_aluguel.id,
                                            'product_id': self.prod_aluguel.id}],
                         'conta', self.chave())
        self.conta_energia.sudo().active = False   # the account of version 1 was archived
        antes = len(self._decisoes(linha))
        res = self.api().desfazer([linha.id], 'conta', self.chave())
        self.assertEqual(res['feitas'], [], "nothing undone")
        self.assertIn('cannot be restored', res['recusadas'][0]['motivo'])
        self.assertIn('archived', res['recusadas'][0]['motivo'])
        self.assertEqual(self.natureza(linha).account_id, self.conta_aluguel)
        self.assertEqual(len(self._decisoes(linha)), antes, "no 'undone' in the trail")
        self.assertEqual(versoes.versao_vigente(self.env, linha).resultado, 'corrigida')

    # --- BUG-5 (a): reset to draft + delete the entry keeps the trail --------------------
    def test_bug5_apagar_lancamento_com_decisao_recusado(self):
        linha = self.criar_linha(valor=-50.0, texto='ENERGIA')
        self.lancar(linha, self.conta_energia)
        aplicador.desfazer(self.env, linha, 'errei', self.chave())
        move = linha.move_id.sudo()
        move.button_draft()
        with self.assertRaisesRegex(UserError, 'cannot be deleted.*reconciliation decision'):
            move.unlink()
        self.assertTrue(linha.exists())
        self.assertTrue(all(d.statement_line_id == linha for d in self._decisoes(linha)))
        sem = self.criar_linha(valor=-5.0)
        sem.move_id.sudo().button_draft()
        sem.move_id.sudo().unlink()   # no decision: deletion still allowed
        self.assertFalse(sem.exists())

    # --- Owner's decision 15/12 11:15: investment income takes the bank ------------------
    def test_rendimento_leva_o_banco(self):
        conta = self.env['account.account'].sudo().create({
            'code': '4.99.20', 'name': 'Investment income', 'account_type': 'income_other',
            'company_ids': [Command.set(self.empresas['A'].ids)]})
        self.env['account.reconcile.model'].sudo().create({
            'name': 'Rendimento', 'company_id': self.empresas['A'].id,
            'gzc_chave': 'regra_br:rendimento', 'trigger': 'manual',
            'match_label': 'match_regex', 'match_label_param': 'RENDIMENTO',
            'line_ids': [Command.create({'account_id': conta.id, 'amount_type': 'percentage',
                                         'amount_string': '100'})]})
        linha = self.criar_linha(valor=4.2, texto='RENDIMENTO APLIC AUT')
        self.lancar(linha, conta)
        self.assertEqual(self.linhas_na_conta(linha, conta).partner_id, self.banco)

    # --- BUG-7: undoing a Complete never clears the bank leg's partner -------------------
    def test_bug7_desfazer_completar_mantem_parceiro_do_banco(self):
        self.journal.sudo().gzc_parceiro_banco_id = False
        linha = self.criar_linha(valor=-12.5, texto='TARIFA')
        self.lancar(linha, self.contas['A']['tarifa'])
        tarifa = self.linhas_na_conta(linha, self.contas['A']['tarifa'])
        self.assertFalse(tarifa.partner_id)
        liquidez = linha._seek_for_lines()[0]
        linha.move_id.with_context(skip_readonly_check=True).write(
            {'line_ids': [Command.update(liquidez.id, {'partner_id': self.banco.id})]})
        self.journal.sudo().gzc_parceiro_banco_id = self.banco
        self.api().completar_lote([linha.id], self.chave())
        self.assertEqual(self.linhas_na_conta(linha, self.contas['A']['tarifa']).partner_id,
                         self.banco)
        res = self.api().desfazer([linha.id], 'parceiro', self.chave())
        self.assertEqual(res['feitas'], [linha.id])
        linha.invalidate_recordset()
        self.assertFalse(self.linhas_na_conta(linha, self.contas['A']['tarifa']).partner_id,
                         "the nature line is blank again")
        self.assertEqual(linha._seek_for_lines()[0].partner_id, self.banco,
                         "the bank leg keeps the partner it had")

    # --- SEG-8: partner of another company refused in Correct and Complete ---------------
    def test_seg8_parceiro_de_outra_empresa_recusado(self):
        alheio = self.env['res.partner'].sudo().create(
            {'name': 'Partner of B', 'company_id': self.empresas['B'].id})
        linha = self.criar_linha(valor=-40.0, texto='DIVERSOS')
        self.lancar(linha, self.conta_sem)
        res = self.api().completar_lote([linha.id], self.chave(), partner_id=alheio.id)
        self.assertEqual(res['feitas'], [])
        self.assertIn('another company', res['puladas'][0]['motivo'])
        with self.assertRaisesRegex(UserError, 'another company'):
            versoes.corrigir(self.env, linha, [{'aml_id': self.natureza(linha).id,
                                                'partner_id': alheio.id}], 'parceiro',
                             self.chave())
        self.assertFalse(self.natureza(linha).partner_id)

    # --- BUG-9: changing the partner does not pull an analytic model in silently --------
    def test_bug9_corrigir_parceiro_nao_puxa_analitica_do_modelo(self):
        plano = self.env['account.analytic.plan'].sudo().create({'name': 'Units'})
        analitica = self.env['account.analytic.account'].sudo().create(
            {'name': 'Unit X', 'plan_id': plano.id, 'company_id': self.empresas['A'].id})
        self.env['account.analytic.distribution.model'].sudo().create({
            'partner_id': self.fornecedor.id, 'company_id': self.empresas['A'].id,
            'analytic_distribution': {str(analitica.id): 100}})
        linha = self.criar_linha(valor=-40.0, texto='DIVERSOS')
        self.lancar(linha, self.conta_sem)
        nat = self.natureza(linha)
        self.assertFalse(nat.analytic_distribution)
        previa = self.api().corrigir_previa(linha.id, [{'aml_id': nat.id,
                                                        'partner_id': self.fornecedor.id}])
        self.assertEqual(previa['caminho'], 'no_lugar')
        versoes.corrigir(self.env, linha, [{'aml_id': nat.id, 'partner_id': self.fornecedor.id}],
                         'parceiro', self.chave())
        nat = self.natureza(linha)
        self.assertEqual(nat.partner_id, self.fornecedor)
        self.assertFalse(nat.analytic_distribution, "what the preview showed is what was saved")

    # --- ENG-6: the preview and the Complete queue use ONE nature rule -------------------
    def test_eng6_previa_e_fila_mesma_regra(self):
        adiant = self.env['account.account'].sudo().create({
            'code': '1.99.30', 'name': 'Advances to suppliers', 'account_type': 'asset_current',
            'reconcile': True, 'company_ids': [Command.set(self.empresas['A'].ids)]})
        dados = self.dados['A']
        aberto = self.env['account.move'].sudo().with_company(self.empresas['A']).create({
            'move_type': 'entry', 'journal_id': dados['default_journal_misc'].id,
            'date': '2026-09-01',
            'line_ids': [
                Command.create({'account_id': adiant.id, 'balance': -60.0, 'name': 'Open'}),
                Command.create({'account_id': dados['default_account_expense'].id,
                                'balance': 60.0, 'name': 'Counterpart'})]})
        aberto.action_post()
        item = aberto.line_ids.filtered(lambda l: l.account_id == adiant)
        linha = self.criar_linha(valor=-60.0, texto='ADIANTAMENTO')
        previa = self.api().simular(linha.id, {'acao': 'casar', 'aml_ids': item.ids})
        self.assertTrue(previa['ok'], previa['bloqueios'])
        self.assertFalse([l for l in previa['linhas_lancamento'] if l['natureza']],
                         "a matched line is not a nature line")
        self.assertFalse([a for a in previa['avisos'] if 'Complete' in a])
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': item.ids})
        fila = self.api().fila({'aba': 'completar'})
        self.assertNotIn(linha.id, [l['id'] for l in fila['linhas']], "same answer as the queue")


@tagged('post_install', '-at_install')
class TestConc12DecisoesDono(Conc12Common):
    """Owner's decisions of 15/12 (round 1): every test fails on a4943c4."""

    # --- 1. SEG-1: Complete does not make whoever completed the author ------------------
    def test_seg1_completar_nao_torna_o_operador_autor(self):
        linha = self.criar_linha(valor=-40.0, texto='DIVERSOS')
        self.lancar(linha, self.conta_sem, env=self.env(user=self.operador))
        res = self.api(self.operador2).completar_lote([linha.id], self.chave(),
                                                      partner_id=self.fornecedor.id)
        self.assertEqual(res['feitas'], [linha.id])
        nat = self.natureza(linha)
        with self.assertRaisesRegex(AccessError, r'gzc_c12_op .*did it on'):
            versoes.corrigir(self.env(user=self.operador2), linha.with_user(self.operador2),
                             [{'aml_id': nat.id, 'account_id': self.conta_aluguel.id}],
                             'conta', self.chave())
        self.assertEqual(self.natureza(linha).account_id, self.conta_sem)
        # The author of the booking still corrects their own of the day with one tap.
        versoes.corrigir(self.env(user=self.operador), linha.with_user(self.operador),
                         [{'aml_id': nat.id, 'account_id': self.conta_aluguel.id}],
                         'conta', self.chave())

    def test_seg1_completar_legado_continua_pelo_ciclo(self):
        linha = self.criar_linha(valor=-40.0, texto='DIVERSOS')
        self.conciliar_linha(linha, self.conta_sem)   # reconciled outside this screen
        self.api().completar_lote([linha.id], self.chave(), partner_id=self.fornecedor.id)
        nat = self.natureza(linha)
        previa = self.api().corrigir_previa(linha.id, [{'aml_id': nat.id, 'name': 'X'}])
        self.assertEqual(previa['caminho'], 'ciclo')
        self.assertTrue(previa['exige_texto'], "legacy: only a Manager, with a free text")

    # --- 3. MCP desconciliar_linhas: total undo (owner of the rule: aplicador) ---------
    def test_bug4_desfazer_total_de_linha_corrigida_volta_a_pendentes(self):
        bill = self.init_invoice('in_invoice', partner=self.fornecedor, amounts=[100.0],
                                 taxes=[], invoice_date='2026-09-01', post=True)
        pagar = bill.line_ids.filtered(lambda l: l.account_id.account_type == 'liability_payable')
        linha = self.criar_linha(valor=-101.0)
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': pagar.ids,
                             'justificativa': 'tarifa do boleto',
                             'diferenca': {'modo': 'baixar',
                                           'account_id': self.contas['A']['tarifa'].id}})
        dif = self.linhas_na_conta(linha, self.contas['A']['tarifa'])
        versoes.corrigir(self.env, linha, [{'aml_id': dif.id, 'product_id': False,
                                            'account_id': self.contas['A']['juros_pagos'].id}],
                         'conta', self.chave())
        res = self.api().desfazer([linha.id], 'MCP desconciliar_linhas', self.chave(),
                                  total=True)
        self.assertEqual(res['feitas'], [linha.id])
        linha.invalidate_recordset()
        bill.invalidate_recordset()
        self.assertFalse(linha.is_reconciled, "back to Pending, not to the previous version")
        self.assertEqual(linha.gzc_estado, 'pendente')
        self.assertEqual(bill.payment_state, 'not_paid')
        self.assertFalse(versoes.versao_vigente(self.env, linha))
        self.assertFalse(self.linhas_na_conta(linha, self.contas['A']['juros_pagos']))

    # --- 4. Dismiss from the Complete queue with a reason (Manager) ---------------------
    def test_dispensar_completar_com_motivo(self):
        linha = self.criar_linha(valor=4.2, texto='RENDIMENTO', data='2026-09-10')
        self.lancar(linha, self.conta_sem)
        A = self.empresas['A']
        A.sudo().gzc_completar_para_fechar = True
        inicio, fim = fields.Date.to_date('2026-09-01'), fields.Date.to_date('2026-09-30')
        self.assertEqual(versoes.verificacao_fechamento(self.env, A, inicio, fim)['quantidade'], 1)
        res = self.api(self.operador).dispensar_completar([linha.id], '999999', self.chave())
        self.assertEqual(res['feitas'], [], "Manager only")
        res = self.api().dispensar_completar([linha.id], ' ', self.chave())
        self.assertEqual(res['feitas'], [], "a reason is required")
        res = self.api().dispensar_completar([linha.id], '999999: rendimento sem parceiro',
                                             self.chave())
        self.assertEqual(res['feitas'], [linha.id])
        self.assertNotIn(linha.id, [l['id'] for l in self.api().fila({'aba': 'completar'})['linhas']])
        self.assertEqual(versoes.verificacao_fechamento(self.env, A, inicio, fim)['quantidade'], 0)
        trilha = versoes.linha_do_tempo(self.env, linha)
        self.assertEqual(trilha[-1]['resultado'], 'dispensada')
        self.assertIn('999999', trilha[-1]['motivo'])
        self.assertEqual(versoes.versao_vigente(self.env, linha).resultado, 'manual',
                         "a dismissal is not a version")
        aplicador.desfazer(self.env, linha, 'errei', self.chave())
        self.assertFalse(linha.gzc_completar_dispensa, "undone: the dismissal no longer holds")


@tagged('post_install', '-at_install')
class TestConc12Rodada2(Conc12Common):
    """CONC12 round 2 (reaudit N1, N2, N4): every test fails on c023d75 (N4: if the guard it
    protects is removed)."""

    # --- N1: Redo of a Complete keeps the mark: the operator does not become the author ----
    def test_n1_refazer_completar_nao_torna_o_operador_autor(self):
        linha = self.criar_linha(valor=-40.0, texto='DIVERSOS')
        self.lancar(linha, self.conta_sem, env=self.env(user=self.operador))
        api2 = self.api(self.operador2)
        res = api2.completar_lote([linha.id], self.chave(), partner_id=self.fornecedor.id)
        self.assertEqual(res['feitas'], [linha.id])
        desfeito = api2.desfazer([linha.id], 'parceiro', self.chave())
        self.assertEqual(desfeito['feitas'], [linha.id])
        self.assertFalse(self.natureza(linha).partner_id)
        refeito = api2.refazer(desfeito['decisao_ids'][0], self.chave())
        self.assertTrue(refeito['ok'])
        self.assertEqual(self.natureza(linha).partner_id, self.fornecedor)
        vigente = versoes.versao_vigente(self.env, linha)
        self.assertTrue(versoes.e_completar(vigente), "the redone version is still a Complete")
        self.assertEqual(versoes.versao_autora(vigente).create_uid, self.operador,
                         "the author stays who booked the line")
        nat = self.natureza(linha)
        with self.assertRaisesRegex(AccessError, r'gzc_c12_op .*did it on'):
            versoes.corrigir(self.env(user=self.operador2), linha.with_user(self.operador2),
                             [{'aml_id': nat.id, 'account_id': self.conta_aluguel.id}],
                             'conta', self.chave())
        self.assertEqual(self.natureza(linha).account_id, self.conta_sem)

    # --- N2: undoing a Complete of a legacy booking writes in place -------------------------
    def test_n2_desfazer_completar_legado_grava_no_lugar(self):
        linha = self.criar_linha(valor=-40.0, texto='DIVERSOS')
        self.conciliar_linha(linha, self.conta_sem)   # reconciled outside this screen
        self.api().completar_lote([linha.id], self.chave(), partner_id=self.fornecedor.id)
        antes = self.natureza(linha)
        self.assertEqual(antes.partner_id, self.fornecedor)
        res = self.api().desfazer([linha.id], 'parceiro', self.chave())
        self.assertEqual(res['feitas'], [linha.id])
        desfeita = self.env['gzc.decisao'].browse(res['decisao_ids'][0])
        self.assertEqual(desfeita.resultado, 'desfeita')
        self.assertEqual(desfeita.rateio_json.get('caminho'), 'no_lugar',
                         "undoing a Complete only gives the blanks back, in place")
        depois = self.natureza(linha)
        self.assertEqual(depois.ids, antes.ids, "the lines were not rebuilt (no undo + redo)")
        self.assertFalse(depois.partner_id)
        self.assertTrue(linha.is_reconciled)

    # --- N4: learning only when account, product or partner changes (BUG-12) ----------------
    def test_bug12_aprendizado_so_quando_muda_conta_produto_ou_parceiro(self):
        linha = self.criar_linha(valor=-80.0, texto='CELESC')
        self.lancar(linha, self.conta_energia, partner_id=self.fornecedor.id)
        nat = self.natureza(linha)
        with patch.object(aprendizado, 'registrar', wraps=aprendizado.registrar) as registrar:
            versoes.corrigir(self.env, linha, [{'aml_id': nat.id, 'name': 'CELESC 11/2026'}],
                             'conta', self.chave())
            self.assertEqual(self.natureza(linha).name, 'CELESC 11/2026')
            self.assertFalse(registrar.called, "a label fix teaches nothing")
            versoes.corrigir(self.env, linha, [{'aml_id': nat.id,
                                                'account_id': self.conta_aluguel.id}],
                             'conta', self.chave())
            self.assertEqual([c.args[2] for c in registrar.call_args_list],
                             ['desfez', 'aplicou'], "an account fix unlearns and learns")
