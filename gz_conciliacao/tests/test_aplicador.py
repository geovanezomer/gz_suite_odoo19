# -*- coding: utf-8 -*-
"""T6 — application kernel (decisao_admin §3.7, §5 T6; red list D-2, D-8, D-9).

Every test checks the accounting result, not only "no exception": the
statement move stays balanced and posted, the bank account is moved exactly
once, and the matched items end with the expected residual.
"""
from contextlib import contextmanager
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.motor import VERSAO_MOTOR
from odoo.addons.gz_conciliacao.services import aplicador, auditoria, sugestoes
from odoo.addons.gz_conciliacao.services.aplicador import SugestaoMudou

from .common_gzc import GzcCommon


class AplicadorCommon(GzcCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.parceiro = cls.partner_a
        cls.contas = {}
        for sigla in ('A', 'B'):
            empresa = cls.empresas[sigla]
            cls.contas[sigla] = {
                chave: cls.env['account.account'].sudo().create({
                    'code': codigo, 'name': nome, 'account_type': tipo,
                    'company_ids': [Command.set(empresa.ids)], 'reconcile': reconcile})
                for chave, codigo, nome, tipo, reconcile in (
                    ('tarifa', '3.99.01', 'Bank fees', 'expense', False),
                    ('juros_pagos', '3.99.02', 'Interest paid', 'expense', False),
                    ('juros_recebidos', '4.99.01', 'Interest received', 'income_other', False),
                    ('desconto_concedido', '3.99.03', 'Discount granted', 'expense', False),
                    ('desconto_obtido', '4.99.02', 'Discount obtained', 'income_other', False),
                    ('mutuo', '1.99.01', 'Intercompany loan', 'asset_current', False),
                )
            }
            c = cls.contas[sigla]
            empresa.sudo().write({
                'gzc_conta_tarifa_id': c['tarifa'].id,
                'gzc_conta_juros_pagos_id': c['juros_pagos'].id,
                'gzc_conta_juros_recebidos_id': c['juros_recebidos'].id,
                'gzc_conta_desconto_concedido_id': c['desconto_concedido'].id,
                'gzc_conta_desconto_obtido_id': c['desconto_obtido'].id,
            })
        A, B = cls.empresas['A'], cls.empresas['B']
        cls.env['gzc.par.empresa'].sudo().create([
            {'company_id': A.id, 'company_par_id': B.id, 'account_id': cls.contas['A']['mutuo'].id,
             'active': True},
            {'company_id': B.id, 'company_par_id': A.id, 'account_id': cls.contas['B']['mutuo'].id,
             'active': True},
        ])
        cls._n_chave = 0

    # ------------------------------------------------------------ helpers
    @classmethod
    def titulo(cls, valor, tipo='receber', sigla='A', parceiro=None, vencimento='2026-09-05'):
        """Posted open item: receivable (+residual) or payable (−residual)."""
        dados = cls.dados[sigla]
        parceiro = parceiro or cls.parceiro
        if tipo == 'receber':
            conta, contra, sinal = (dados['default_account_receivable'],
                                    dados['default_account_revenue'], 1)
        else:
            conta, contra, sinal = (dados['default_account_payable'],
                                    dados['default_account_expense'], -1)
        move = cls.env['account.move'].sudo().with_company(dados['company']).create({
            'move_type': 'entry',
            'journal_id': dados['default_journal_misc'].id,
            'date': '2026-09-01',
            'line_ids': [
                Command.create({'account_id': conta.id, 'partner_id': parceiro.id,
                                'balance': sinal * valor, 'date_maturity': vencimento,
                                'name': 'Title'}),
                Command.create({'account_id': contra.id, 'balance': -sinal * valor,
                                'name': 'Counterpart'}),
            ],
        })
        move.action_post()
        return move.line_ids.filtered(lambda l: l.account_id == conta).sudo(False)

    def chave(self):
        type(self)._n_chave += 1
        return 'chave-%s-%s' % (self._testMethodName, self._n_chave)

    def aplicar(self, linha, decisao, chave=None, env=None, **kwargs):
        env = env or self.env
        return aplicador.aplicar(env, linha.with_env(env), decisao, chave or self.chave(),
                                 **kwargs)

    def assert_move_integro(self, linha, n_liquidez=1):
        """Balanced, posted, one liquidity line with the bank amount (D-8, D-9)."""
        move = linha.move_id
        move.invalidate_recordset()
        self.assertEqual(move.state, 'posted')
        self.assertAlmostEqual(sum(move.line_ids.mapped('debit')),
                               sum(move.line_ids.mapped('credit')), 2)
        banco = move.line_ids.filtered(
            lambda l: l.account_id == linha.journal_id.default_account_id)
        self.assertEqual(len(banco), n_liquidez, "exactly one line on the bank account")
        self.assertAlmostEqual(banco.balance, linha.amount, 2)
        linha.invalidate_recordset(['is_reconciled', 'amount_residual'])
        self.assertTrue(linha.is_reconciled)
        self.assertAlmostEqual(linha.amount_residual, 0.0, 2)

    def linhas_na_conta(self, linha, conta):
        return linha.move_id.line_ids.filtered(lambda l: l.account_id == conta)

    @contextmanager
    def observar_estado(self):
        """Count button_draft/action_post calls without changing them (D-8)."""
        Move = type(self.env['account.move'])
        chamadas = []
        orig_draft, orig_post = Move.button_draft, Move.action_post

        # Calls on an empty recordset (core undo unlinking no payment) move nothing.
        def draft(registros):
            if registros:
                chamadas.append(('button_draft', registros.ids))
            return orig_draft(registros)

        def post(registros, *a, **k):
            if registros:
                chamadas.append(('action_post', registros.ids))
            return orig_post(registros, *a, **k)

        with patch.object(Move, 'button_draft', draft), patch.object(Move, 'action_post', post):
            yield chamadas

    def bloquear(self, empresa, data):
        """Lock the period directly (the core refuses to lock with open statement lines,
        which is exactly the situation of an old statement imported late)."""
        self.env.cr.execute("UPDATE res_company SET fiscalyear_lock_date = %s WHERE id = %s",
                            (data, empresa.id))
        self.env['res.company'].invalidate_model()


@tagged('post_install', '-at_install')
class TestAplicadorSinais(AplicadorCommon):
    """Sign table (fecha / baixa diferença / parcial) in both directions."""

    def test_fecha_entrada_e_saida(self):
        for tipo, valor in (('receber', 100.0), ('pagar', -100.0)):
            with self.subTest(tipo=tipo):
                titulo = self.titulo(100.0, tipo)
                linha = self.criar_linha(valor=valor)
                checked = linha.move_id.checked
                res = self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids})
                self.assertTrue(res['ok'])
                self.assertFalse(res['repetida'])
                self.assert_move_integro(linha)
                titulo.invalidate_recordset()
                self.assertTrue(titulo.reconciled)
                self.assertAlmostEqual(titulo.amount_residual, 0.0, 2)
                self.assertEqual(linha.move_id.checked, checked, "checked is never written")
                contra = self.linhas_na_conta(linha, titulo.account_id)
                self.assertAlmostEqual(contra.balance, -titulo.balance, 2)
                self.assertEqual(linha.partner_id, self.parceiro,
                                 "partner set through the liquidity line")

    def test_baixa_diferenca_quatro_sinais(self):
        """Δ calculated, never chosen: account by direction and sign (§3.6)."""
        c = self.contas['A']
        casos = (
            # (tipo, título, banco, conta esperada, balance esperado da diferença)
            ('receber', 100.50, 100.0, c['desconto_concedido'], 0.50),
            ('receber', 100.0, 100.40, c['juros_recebidos'], -0.40),
            ('pagar', 100.50, -100.0, c['desconto_obtido'], -0.50),
            ('pagar', 100.0, -100.40, c['juros_pagos'], 0.40),
        )
        for tipo, valor_titulo, banco, conta, balance in casos:
            with self.subTest(tipo=tipo, banco=banco):
                titulo = self.titulo(valor_titulo, tipo)
                linha = self.criar_linha(valor=banco)
                res = self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids,
                                           'diferenca': {'modo': 'baixar'}})
                self.assert_move_integro(linha)
                titulo.invalidate_recordset()
                self.assertTrue(titulo.reconciled)
                dif = self.linhas_na_conta(linha, conta)
                self.assertEqual(len(dif), 1)
                self.assertAlmostEqual(dif.balance, balance, 2)
                decisao = self.env['gzc.decisao'].browse(res['decisao_id'])
                self.assertEqual(decisao.diferenca_account_id, conta)
                self.assertFalse(decisao.revisar)

    def test_parcial_entrada_e_saida(self):
        for tipo, banco, residual in (('receber', 60.0, 40.0), ('pagar', -60.0, -40.0)):
            with self.subTest(tipo=tipo):
                titulo = self.titulo(100.0, tipo)
                linha = self.criar_linha(valor=banco)
                self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids,
                                     'diferenca': {'modo': 'parcial'}})
                self.assert_move_integro(linha)
                titulo.invalidate_recordset()
                self.assertFalse(titulo.reconciled)
                self.assertAlmostEqual(titulo.amount_residual, residual, 2)

    def test_diferenca_sem_modo_recusada(self):
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=90.0)
        n_linhas = len(linha.move_id.line_ids)
        with self.assertRaisesRegex(UserError, 'differ by'):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids})
        self.assertEqual(len(linha.move_id.line_ids), n_linhas)
        self.assertFalse(linha.is_reconciled)

    def test_diferenca_material_so_gestor_com_justificativa(self):
        operador = self.criar_usuario('gzc_t6_op_mat', 'gz_conciliacao.group_gzc_operador')
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=90.0)
        decisao = {'acao': 'casar', 'aml_ids': titulo.ids, 'diferenca': {'modo': 'baixar'}}
        with self.assertRaises(AccessError):
            self.aplicar(linha, decisao, env=self.env(user=operador))
        with self.assertRaisesRegex(UserError, 'justification'):
            self.aplicar(linha, decisao)
        res = self.aplicar(linha, dict(decisao, justificativa='Desconto negociado'))
        self.assert_move_integro(linha)
        gravada = self.env['gzc.decisao'].browse(res['decisao_id'])
        self.assertTrue(gravada.revisar, "material write-off goes to the review queue")
        self.assertTrue(gravada.motivo_revisar)
        self.assertEqual(gravada.justificativa, 'Desconto negociado')
        # Δ = |line| − Σ|items| (§3.6): negative when the bank amount is smaller.
        self.assertAlmostEqual(gravada.diferenca, -10.0, 2)

    def test_adiantamento(self):
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=130.0)
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids,
                             'diferenca': {'modo': 'adiantamento'}})
        self.assert_move_integro(linha)
        recebivel = self.linhas_na_conta(linha, titulo.account_id)
        self.assertEqual(len(recebivel), 2)
        self.assertAlmostEqual(sum(recebivel.mapped('balance')), -130.0, 2)
        aberto = recebivel.filtered(lambda l: not l.reconciled)
        self.assertAlmostEqual(aberto.amount_residual, -30.0, 2)


@tagged('post_install', '-at_install')
class TestAplicadorDefeitos(AplicadorCommon):
    """Red list D-2, D-8, D-9 in the new kernel."""

    def test_d2_banco_menor_que_titulo_com_conta_de_tarifa(self):
        """Bank 100.00 × title 100.13 with the fee account: balanced, title settled."""
        tarifa = self.contas['A']['tarifa']
        titulo = self.titulo(100.13)
        linha = self.criar_linha(valor=100.0, texto='PIX RECEBIDO ZETA ORTO')
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids,
                             'diferenca': {'modo': 'baixar', 'account_id': tarifa.id}})
        self.assert_move_integro(linha)
        titulo.invalidate_recordset()
        self.assertTrue(titulo.reconciled, "D-2: title settled")
        dif = self.linhas_na_conta(linha, tarifa)
        self.assertAlmostEqual(dif.debit, 0.13, 2, "D-2: fee is a 0.13 debit")

    def test_d8_estado_do_move_inalterado(self):
        titulo = self.titulo(432.0)
        casos = (
            (self.criar_linha(valor=432.0), {'acao': 'casar', 'aml_ids': titulo.ids}),
            (self.criar_linha(valor=-50.0), {'acao': 'lancar', 'rateio': [
                {'account_id': self.company_data['default_account_expense'].id, 'valor': 50.0}]}),
            (self.criar_linha(valor=-70.0), {'acao': 'transferir',
                                             'journal_destino_id':
                                                 self.company_data['default_journal_cash'].id}),
        )
        for linha, decisao in casos:
            with self.subTest(acao=decisao['acao']):
                with self.observar_estado() as chamadas:
                    self.aplicar(linha, decisao)
                    res = aplicador.desfazer(self.env, linha, 'teste', self.chave())
                self.assertEqual(res['feitas'], linha.ids)
                self.assertEqual(chamadas, [], "D-8: no button_draft/action_post")
                self.assertEqual(linha.move_id.state, 'posted')

    def test_d8_nunca_escreve_campos_sincronizados_na_linha(self):
        """partner_id/payment_ref/amount are never written on the statement line directly
        (``_synchronize_to_moves`` would delete the counterparts)."""
        Linha = type(self.env['account.bank.statement.line'])
        original = Linha.write
        diretas = []

        def observar(registros, vals):
            if not registros.env.context.get('skip_account_move_synchronization'):
                diretas.append(set(vals))
            return original(registros, vals)

        titulo = self.titulo(80.0)
        linha = self.criar_linha(valor=80.0)
        with patch.object(Linha, 'write', observar):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids,
                                 'partner_id': self.parceiro.id})
        sincronizados = {'partner_id', 'payment_ref', 'amount', 'amount_currency',
                         'foreign_currency_id', 'currency_id'}
        self.assertFalse([v for v in diretas if v & sincronizados], diretas)
        self.assert_move_integro(linha)

    def test_d9_transferencia_banco_movimentado_uma_vez(self):
        """Same-company transfer: no second liquidity line, each bank moved once."""
        banco = self.company_data['default_journal_bank']
        caixa = self.company_data['default_journal_cash']
        saida = self.criar_linha(valor=-900.0)
        entrada = self.criar_linha(valor=900.0, journal_id=caixa.id)
        self.aplicar(saida, {'acao': 'transferir', 'journal_destino_id': caixa.id,
                             'linha_par_id': entrada.id})
        for linha in (saida, entrada):
            self.assert_move_integro(linha)
        for journal, valor in ((banco, -900.0), (caixa, 900.0)):
            movimentos = self.env['account.move.line'].search([
                ('account_id', '=', journal.default_account_id.id),
                ('move_id', 'in', (saida | entrada).move_id.ids)])
            self.assertAlmostEqual(sum(movimentos.mapped('balance')), valor, 2,
                                   "D-9: bank moved exactly once")
        transito = self.env.company.transfer_account_id
        pernas = (self.linhas_na_conta(saida, transito) | self.linhas_na_conta(entrada, transito))
        self.assertEqual(len(pernas), 2)
        self.assertTrue(all(pernas.mapped('reconciled')))

    def test_d9_contrapartida_na_conta_do_banco_recusada(self):
        linha = self.criar_linha(valor=-10.0)
        caixa = self.company_data['default_journal_cash']
        for conta in (linha.journal_id.default_account_id, caixa.default_account_id):
            with self.assertRaisesRegex(UserError, 'move the bank twice'):
                self.aplicar(linha, {'acao': 'lancar', 'rateio': [
                    {'account_id': conta.id, 'valor': 10.0}]})
        self.assertFalse(linha.is_reconciled)


@tagged('post_install', '-at_install')
class TestAplicadorFormas(AplicadorCommon):
    """1:N, N:1, lancar, transfers, intercompany."""

    def test_1_n_total_e_parcial(self):
        t1 = self.titulo(100.0, vencimento='2026-08-20')
        t2 = self.titulo(200.0, vencimento='2026-09-02')
        linha = self.criar_linha(valor=300.0)
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': (t2 | t1).ids})
        self.assert_move_integro(linha)
        (t1 | t2).invalidate_recordset()
        self.assertTrue(all((t1 | t2).mapped('reconciled')))

        t3 = self.titulo(100.0, vencimento='2026-08-20')
        t4 = self.titulo(200.0, vencimento='2026-09-02')
        linha = self.criar_linha(valor=250.0)
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': (t4 | t3).ids,
                             'diferenca': {'modo': 'parcial'}})
        self.assert_move_integro(linha)
        (t3 | t4).invalidate_recordset()
        self.assertTrue(t3.reconciled, "oldest due date is settled first")
        self.assertAlmostEqual(t4.amount_residual, 50.0, 2)

    def test_1_n_valores_digitados(self):
        t1 = self.titulo(100.0)
        t2 = self.titulo(200.0)
        linha = self.criar_linha(valor=250.0)
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': (t1 | t2).ids,
                             'valores': {str(t2.id): 150.0}})
        self.assert_move_integro(linha)
        (t1 | t2).invalidate_recordset()
        self.assertTrue(t1.reconciled)
        self.assertAlmostEqual(t2.amount_residual, 50.0, 2)

    def test_n_1_linhas_irmas(self):
        titulo = self.titulo(100.0)
        l1 = self.criar_linha(valor=60.0, data='2026-09-10')
        l2 = self.criar_linha(valor=40.0, data='2026-09-11')
        res = self.aplicar(l1, {'acao': 'casar', 'aml_ids': titulo.ids, 'linhas_irmas': l2.ids})
        for linha in (l1, l2):
            self.assert_move_integro(linha)
        titulo.invalidate_recordset()
        self.assertTrue(titulo.reconciled)
        self.assertEqual(len(res['decisao_ids']), 2)
        self.assertEqual(set(res['linha_ids']), {l1.id, l2.id})

    def test_n_1_excesso_recusado(self):
        titulo = self.titulo(100.0)
        l1 = self.criar_linha(valor=60.0)
        l2 = self.criar_linha(valor=50.0)
        with self.assertRaisesRegex(UserError, 'exceed'):
            self.aplicar(l1, {'acao': 'casar', 'aml_ids': titulo.ids, 'linhas_irmas': l2.ids})
        self.assertFalse(l1.is_reconciled or l2.is_reconciled)

    def test_lancar_rateio_com_parceiro_produto_analitico(self):
        despesa = self.company_data['default_account_expense']
        tarifa = self.contas['A']['tarifa']
        linha = self.criar_linha(valor=-1181.25, texto='PIX ENVIADO TRUXTON')
        self.aplicar(linha, {'acao': 'lancar', 'partner_id': self.parceiro.id, 'rateio': [
            {'account_id': despesa.id, 'valor': 1180.0, 'rotulo': 'Serviço',
             'product_id': self.product_a.id},
            {'account_id': tarifa.id, 'valor': 1.25, 'rotulo': 'Tarifa'},
        ]})
        self.assert_move_integro(linha)
        d = self.linhas_na_conta(linha, despesa)
        self.assertAlmostEqual(d.balance, 1180.0, 2)
        self.assertEqual(d.product_id, self.product_a)
        self.assertEqual(d.partner_id, self.parceiro)
        self.assertFalse(d.analytic_distribution)
        self.assertAlmostEqual(self.linhas_na_conta(linha, tarifa).balance, 1.25, 2)
        self.assertEqual(linha.partner_id, self.parceiro)

    def test_lancar_soma_errada_recusada(self):
        linha = self.criar_linha(valor=-100.0)
        with self.assertRaisesRegex(UserError, 'adds up'):
            self.aplicar(linha, {'acao': 'lancar', 'rateio': [
                {'account_id': self.company_data['default_account_expense'].id,
                 'valor': 90.0}]})

    def test_transferencia_uma_ponta_depois_a_outra(self):
        caixa = self.company_data['default_journal_cash']
        transito = self.env.company.transfer_account_id
        saida = self.criar_linha(valor=-500.0)
        self.aplicar(saida, {'acao': 'transferir', 'journal_destino_id': caixa.id})
        self.assert_move_integro(saida)
        perna = self.linhas_na_conta(saida, transito)
        self.assertFalse(perna.reconciled, "waits for the other side on the transfer account")
        self.assertAlmostEqual(perna.amount_residual, 500.0, 2)

        entrada = self.criar_linha(valor=500.0, journal_id=caixa.id)
        self.aplicar(entrada, {'acao': 'transferir', 'aml_ids': perna.ids,
                               'journal_destino_id': saida.journal_id.id})
        self.assert_move_integro(entrada)
        perna.invalidate_recordset()
        self.assertTrue(perna.reconciled)
        self.assertTrue(self.linhas_na_conta(entrada, transito).reconciled)

    def test_intercompany_com_acesso_a_b(self):
        A, B = self.empresas['A'], self.empresas['B']
        la = self.criar_linha('A', valor=-1000.0, texto='TED ENVIADA GZC B')
        lb = self.criar_linha('B', valor=1000.0, texto='TED RECEBIDA GZC A')
        res = self.aplicar(la, {'acao': 'transferir', 'company_destino_id': B.id,
                                'linha_par_id': lb.id})
        self.assertEqual(set(res['linha_ids']), {la.id, lb.id})
        self.assert_move_integro(la)
        self.assert_move_integro(lb.with_company(B))
        mutuo_a = self.linhas_na_conta(la, self.contas['A']['mutuo'])
        mutuo_b = self.linhas_na_conta(lb, self.contas['B']['mutuo'])
        self.assertAlmostEqual(mutuo_a.balance, 1000.0, 2)
        self.assertAlmostEqual(mutuo_b.balance, -1000.0, 2)
        self.assertEqual(mutuo_a.partner_id, B.partner_id)
        self.assertEqual(mutuo_b.partner_id, A.partner_id)
        self.assertFalse(mutuo_a.matched_debit_ids | mutuo_a.matched_credit_ids,
                         "never a cross-company reconcile")
        self.assertEqual(la.gzc_linha_par_id, lb)
        self.assertEqual(lb.gzc_linha_par_id, la)
        self.assertEqual(la.gzc_estado, 'conciliada')
        decisoes = self.env['gzc.decisao'].browse(res['decisao_ids'])
        self.assertEqual(set(decisoes.mapped('acao')), {'intercompany'})
        self.assertEqual(decisoes.company_id, A | B)

    def test_intercompany_sem_acesso_a_b(self):
        B = self.empresas['B']
        operador = self.criar_usuario('gzc_t6_op_a', 'gz_conciliacao.group_gzc_operador', ('A',))
        la = self.criar_linha('A', valor=-300.0)
        lb = self.criar_linha('B', valor=300.0)
        env = self.env(user=operador)
        res = self.aplicar(la, {'acao': 'intercompany', 'company_destino_id': B.id,
                                'linha_par_id': lb.id}, env=env)
        self.assertEqual(res['linha_ids'], la.ids)
        self.assertIn('no access', res['mensagem'])
        self.assert_move_integro(la)
        lb.invalidate_recordset()
        self.assertFalse(lb.is_reconciled, "B is never written without access")
        self.assertFalse(lb.gzc_linha_par_id)
        self.assertEqual(lb.move_id.line_ids.mapped('account_id'),
                         lb.journal_id.default_account_id | lb.journal_id.suspense_account_id)
        self.assertEqual(la.gzc_linha_par_id, lb)
        self.assertEqual(la.gzc_estado, 'aguardando_par')

    def test_intercompany_sem_par_configurado(self):
        C = self.empresas['C']
        la = self.criar_linha('A', valor=-10.0)
        with self.assertRaisesRegex(UserError, 'intercompany pair'):
            self.aplicar(la, {'acao': 'intercompany', 'company_destino_id': C.id})


@tagged('post_install', '-at_install')
class TestAplicadorDesfazer(AplicadorCommon):

    def test_desfazer_casar(self):
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0)
        res = self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids})
        chave = self.chave()
        desfeito = aplicador.desfazer(self.env, linha, 'casou errado', chave)
        self.assertEqual(desfeito['feitas'], linha.ids)
        linha.invalidate_recordset()
        titulo.invalidate_recordset()
        self.assertFalse(linha.is_reconciled)
        self.assertAlmostEqual(titulo.amount_residual, 100.0, 2)
        self.assertEqual(linha.move_id.state, 'posted')
        nova = self.env['gzc.decisao'].browse(desfeito['decisao_ids'])
        self.assertEqual(nova.resultado, 'desfeita')
        self.assertEqual(nova.decisao_desfeita_id.id, res['decisao_id'])
        self.assertEqual(nova.justificativa, 'casou errado')
        # Same key again: nothing new.
        de_novo = aplicador.desfazer(self.env, linha, 'casou errado', chave)
        self.assertEqual(de_novo['repetidas'], linha.ids)
        self.assertEqual(self.env['gzc.decisao'].search_count(
            [('statement_line_id', '=', linha.id), ('resultado', '=', 'desfeita')]), 1)
        # And it can be reconciled again.
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids})
        self.assert_move_integro(linha)

    def test_desfazer_intercompany_limpa_os_dois_lados(self):
        B = self.empresas['B']
        la = self.criar_linha('A', valor=-1000.0)
        lb = self.criar_linha('B', valor=1000.0)
        self.aplicar(la, {'acao': 'intercompany', 'company_destino_id': B.id,
                          'linha_par_id': lb.id})
        res = aplicador.desfazer(self.env, la, 'transferência errada', self.chave())
        self.assertEqual(set(res['feitas']), {la.id, lb.id})
        (la | lb).invalidate_recordset()
        self.assertFalse(la.is_reconciled)
        self.assertFalse(lb.is_reconciled)
        self.assertFalse(la.gzc_linha_par_id)
        self.assertFalse(lb.gzc_linha_par_id)
        self.assertEqual(la.gzc_estado, 'pendente')
        self.assertEqual(lb.gzc_estado, 'pendente')

    def test_desfazer_intercompany_sem_acesso_a_b_recusado(self):
        B = self.empresas['B']
        la = self.criar_linha('A', valor=-1000.0)
        lb = self.criar_linha('B', valor=1000.0)
        self.aplicar(la, {'acao': 'intercompany', 'company_destino_id': B.id,
                          'linha_par_id': lb.id})
        gestor_a = self.criar_usuario('gzc_t6_ge_a', 'gz_conciliacao.group_gzc_gestor', ('A',))
        res = aplicador.desfazer(self.env(user=gestor_a), la.with_user(gestor_a), 'x',
                                 self.chave())
        self.assertEqual(res['feitas'], [])
        self.assertIn('no access', res['recusadas'][0]['motivo'])
        self.assertTrue(la.is_reconciled and lb.is_reconciled)

    def test_desfazer_operador_so_a_propria_do_dia(self):
        op1 = self.criar_usuario('gzc_t6_op1', 'gz_conciliacao.group_gzc_operador')
        op2 = self.criar_usuario('gzc_t6_op2', 'gz_conciliacao.group_gzc_operador')
        titulo = self.titulo(10.0)
        linha = self.criar_linha(valor=10.0)
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids}, env=self.env(user=op1))
        res = aplicador.desfazer(self.env(user=op2), linha.with_user(op2), 'x', self.chave())
        self.assertEqual(res['feitas'], [])
        self.assertTrue(res['recusadas'])
        res = aplicador.desfazer(self.env(user=op1), linha.with_user(op1), 'x', self.chave())
        self.assertEqual(res['feitas'], linha.ids)
        outra = self.criar_linha(valor=5.0)
        with self.assertRaises(AccessError):
            aplicador.desfazer(self.env(user=op1), (linha | outra).with_user(op1), 'x',
                               self.chave())

    def test_desfazer_exige_motivo(self):
        linha = self.criar_linha(valor=5.0)
        with self.assertRaisesRegex(UserError, 'reason'):
            aplicador.desfazer(self.env, linha, '  ', self.chave())


@tagged('post_install', '-at_install')
class TestAplicadorGuardas(AplicadorCommon):
    """Locked period, idempotency, fingerprint, outcome, audit trail."""

    def test_periodo_bloqueado_recusado_antes_de_gravar(self):
        empresa = self.empresas['A']
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0, data='2026-09-10')
        n_linhas = len(linha.move_id.line_ids)
        self.bloquear(empresa, '2026-09-30')
        with self.observar_estado() as chamadas, \
                self.assertRaisesRegex(UserError, 'locked period'):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids})
        self.assertEqual(chamadas, [])
        self.assertEqual(len(linha.move_id.line_ids), n_linhas)
        self.assertFalse(self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)]))

    def test_desfazer_em_periodo_bloqueado_recusado(self):
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0, data='2026-09-10')
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids})
        self.bloquear(self.empresas['A'], '2026-09-30')
        res = aplicador.desfazer(self.env, linha, 'x', self.chave())
        self.assertEqual(res['feitas'], [])
        self.assertIn('lock date', res['recusadas'][0]['motivo'])
        self.assertTrue(linha.is_reconciled)

    def test_idempotencia_mesma_chave(self):
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0)
        chave = self.chave()
        r1 = self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids}, chave=chave)
        r2 = self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids}, chave=chave)
        self.assertFalse(r1['repetida'])
        self.assertTrue(r2['repetida'])
        self.assertEqual(r1['decisao_id'], r2['decisao_id'])
        self.assertEqual(self.env['gzc.decisao'].search_count(
            [('statement_line_id', '=', linha.id)]), 1)
        self.assertEqual(len(titulo.matched_credit_ids | titulo.matched_debit_ids), 1,
                         "one reconciliation only")
        with self.assertRaisesRegex(UserError, 'already reconciled by'):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids})

    def _sugestao(self, linha, amls, **vals):
        sugestao = self.env['gzc.sugestao'].sudo().create(dict({
            'statement_line_id': linha.id, 'acao': 'casar', 'faixa_motor': 'verde',
            'exibicao': 'pronto', 'aml_ids': [Command.set(amls.ids)],
            'versao_motor': VERSAO_MOTOR, 'calculada_em': fields.Datetime.now(),
            'dados': {'alvo': {'aml_ids': amls.ids}}}, **vals))
        sugestao.impressao = sugestoes.impressao_vigente(self.env, sugestao)
        return sugestao.sudo(False)

    def test_impressao_mudou_nao_grava(self):
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0)
        marca = self._sugestao(linha, titulo).impressao
        with self.assertRaises(SugestaoMudou):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids,
                                 'sugestao_impressao': 'antiga'})
        self.assertFalse(linha.is_reconciled)
        res = self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids,
                                   'sugestao_impressao': marca})
        decisao = self.env['gzc.decisao'].browse(res['decisao_id'])
        self.assertEqual(decisao.resultado, 'aceitou')
        self.assertEqual(decisao.faixa, 'verde')
        self.assertEqual(decisao.sugestao_json['impressao'], marca)
        self.assertFalse(linha.gzc_sugestao_ids, "the applied line's suggestion is released")

    def test_impressao_recalculada_residuo_mudou(self):
        """The client sends the stored fingerprint, but the item was partly paid since:
        the recomputed fingerprint differs and nothing is written (§3.5)."""
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0)
        sugestao = self._sugestao(linha, titulo)
        outra = self.criar_linha(valor=30.0)
        self.aplicar(outra, {'acao': 'casar', 'aml_ids': titulo.ids,
                             'diferenca': {'modo': 'parcial'}})
        with self.assertRaises(SugestaoMudou):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids,
                                 'sugestao_impressao': sugestao.impressao})
        self.assertFalse(linha.is_reconciled)

    def test_resultado_ajustou_e_manual(self):
        t1 = self.titulo(100.0)
        t2 = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0)
        self.env['gzc.sugestao'].sudo().create({
            'statement_line_id': linha.id, 'acao': 'casar', 'faixa_motor': 'azul',
            'exibicao': 'confira', 'aml_ids': [Command.set(t1.ids)], 'impressao': 'x'})
        outra = self.criar_linha(valor=100.0)
        self.env['gzc.sugestao'].sudo().create({
            'statement_line_id': outra.id, 'acao': 'casar', 'faixa_motor': 'azul',
            'exibicao': 'confira', 'aml_ids': [Command.set(t2.ids)], 'impressao': 'y',
            'calculada_em': fields.Datetime.now()})
        cron = self.env.ref('gz_conciliacao.gzc_cron_sugerir_pendentes')
        Trigger = self.env['ir.cron.trigger'].sudo()
        antes = Trigger.search_count([('cron_id', '=', cron.id)])
        res = self.aplicar(linha, {'acao': 'casar', 'aml_ids': t2.ids})
        self.assertEqual(self.env['gzc.decisao'].browse(res['decisao_id']).resultado, 'ajustou')
        self.assertGreater(Trigger.search_count([('cron_id', '=', cron.id)]), antes,
                           "the suggestion job is triggered to recalculate the reservation")
        sem = self.criar_linha(valor=-20.0)
        res = self.aplicar(sem, {'acao': 'lancar', 'rateio': [
            {'account_id': self.company_data['default_account_expense'].id, 'valor': 20.0}]})
        self.assertEqual(self.env['gzc.decisao'].browse(res['decisao_id']).resultado, 'manual')

    def test_trilha_e_mensagem(self):
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0)
        res = self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids}, canal='mcp')
        decisao = self.env['gzc.decisao'].browse(res['decisao_id'])
        self.assertEqual(decisao.canal, 'mcp')
        self.assertEqual(decisao.aml_ids, titulo)
        self.assertEqual(decisao.move_ids, linha.move_id)
        self.assertEqual(decisao.company_id, self.empresas['A'])
        self.assertTrue(decisao.versao_motor)
        self.assertIn('Reconciled by', linha.move_id.message_ids[0].body)

    def test_lote_fora_da_politica_vai_para_revisar(self):
        self.empresas['A'].sudo().gzc_teto_pronto = 50.0
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0)
        lote = auditoria.obter_lote(self.env, self.empresas['A'], 'lote-1', 'confirmar')[0]
        # A batch only confirms a current suggestion, with its fingerprint (audit A-1).
        sugestao = self._sugestao(linha, titulo)
        res = self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids,
                                   'sugestao_impressao': sugestao.impressao},
                           canal='lote', lote=lote, sugestao=sugestao)
        decisao = self.env['gzc.decisao'].browse(res['decisao_id'])
        self.assertTrue(decisao.revisar)
        self.assertEqual(decisao.lote_id, lote)
        self.assertTrue(linha.move_id.checked, "review flag is our own, never checked")

    def test_empresa_nao_selecionada_e_grupo(self):
        linha = self.criar_linha('B', valor=10.0)
        env_a = self.env['res.company'].with_context(
            allowed_company_ids=self.empresas['A'].ids).env
        with self.assertRaisesRegex(AccessError, 'not selected'):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': [1]}, env=env_a)
        sem_grupo = self.criar_usuario('gzc_t6_sem', 'account.group_account_user')
        with self.assertRaises(AccessError):
            self.aplicar(self.criar_linha(valor=1.0), {'acao': 'casar', 'aml_ids': [1]},
                         env=self.env(user=sem_grupo))

    def test_titulo_de_outra_empresa_recusado(self):
        titulo_c = self.titulo(100.0, sigla='C')
        linha = self.criar_linha('A', valor=100.0)
        with self.assertRaises(UserError):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo_c.ids})
        self.assertFalse(linha.is_reconciled)
