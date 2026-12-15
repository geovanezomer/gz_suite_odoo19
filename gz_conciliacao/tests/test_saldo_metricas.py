# -*- coding: utf-8 -*-
"""T13 — bank × ledger balance, quality metrics and circuit breaker
(decisao_admin §2.4 ``saldo``/``metricas``, §2.8 item 3, §5 T13, §6 items 1 and 8).

The balance tests check that the explanation adds up **exactly** to the difference (to the
cent) and that ``nao_explicado`` is zero in every synthetic scenario; the metric tests compare
every ratio with a count done by hand on a scenario built here.
"""
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import auditoria, saldo as svc_saldo

from .common_gzc import GzcCommon


def _soma(explicacao):
    return round(sum(explicacao.values()), 2)


class SaldoCommon(GzcCommon):

    _n = 0

    @classmethod
    def _diario(cls, sigla='A'):
        SaldoCommon._n += 1
        empresa = cls.empresas[sigla]
        return cls.env['account.journal'].with_company(empresa).create({
            'name': f'GZC Saldo {sigla}{cls._n}', 'type': 'bank', 'code': f'GS{cls._n}',
            'company_id': empresa.id})

    @classmethod
    def _linha(cls, journal, valor, data, texto='MOVIMENTO', **vals):
        return cls.env['account.bank.statement.line'].with_company(journal.company_id).create({
            'journal_id': journal.id, 'date': data, 'payment_ref': texto, 'amount': valor,
            **vals})

    @classmethod
    def _extrato(cls, linhas, inicio, fim, nome='EXTRATO'):
        return cls.env['account.bank.statement'].with_company(linhas.company_id).create({
            'name': nome, 'balance_start': inicio, 'balance_end_real': fim,
            'line_ids': [Command.set(linhas.ids)]})

    @classmethod
    def _lancamento_banco(cls, journal, valor, data='2026-08-31', rotulo='Manual entry'):
        """Posted misc entry straight on the bank account (no statement line)."""
        sigla = next(s for s, c in cls.empresas.items() if c == journal.company_id)
        dados = cls.dados[sigla]
        move = cls.env['account.move'].with_company(journal.company_id).create({
            'move_type': 'entry', 'journal_id': dados['default_journal_misc'].id, 'date': data,
            'line_ids': [
                Command.create({'account_id': journal.default_account_id.id, 'balance': valor,
                                'name': rotulo}),
                Command.create({'account_id': dados['default_account_revenue'].id,
                                'balance': -valor, 'name': rotulo}),
            ]})
        move.action_post()
        return move

    def _cenario_base(self, sigla='A'):
        """Opening 1000 booked in the ledger, one statement 1000 → 1150 (+200, −50)."""
        journal = self._diario(sigla)
        self._lancamento_banco(journal, 1000.0, rotulo='Opening balance')
        l1 = self._linha(journal, 200.0, '2026-09-02', 'PIX RECEBIDO CLIENTE')
        l2 = self._linha(journal, -50.0, '2026-09-05', 'TARIFA PACOTE')
        extrato = self._extrato(l1 | l2, 1000.0, 1150.0)
        self.conciliar_linha(l1)
        return journal, extrato, l1, l2

    def assertExplicado(self, res, nao_explicado=0.0):
        self.assertIsNotNone(res['diferenca'])
        self.assertAlmostEqual(_soma(res['explicacao']), res['diferenca'], places=2,
                               msg="the explanation must add up to the difference")
        self.assertAlmostEqual(res['diferenca'], round(res['banco'] - res['sistema'], 2), places=2)
        self.assertAlmostEqual(res['explicacao']['nao_explicado'], nao_explicado, places=2)


@tagged('post_install', '-at_install')
class TestSaldo(SaldoCommon):

    def test_base_sem_diferenca(self):
        journal, extrato, l1, l2 = self._cenario_base()
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        self.assertEqual((res['banco'], res['sistema'], res['diferenca']), (1150.0, 1150.0, 0.0))
        self.assertEqual(res['data_saldo'], '2026-09-05')
        self.assertEqual(res['fonte_saldo'], 'extrato')
        self.assertFalse(res['sem_saldo_informado'])
        self.assertEqual(res['explicacao']['saldo_inicial'], 1000.0)
        self.assertEqual(res['explicacao']['sem_extrato'], -1000.0)
        self.assertExplicado(res)
        # An unreconciled line the bank informed does not make the ledger differ (Odoo 19
        # posts the liquidity line at creation): l2 is pending and the difference is zero.
        self.assertFalse(l2.is_reconciled)
        self.assertEqual(res['progresso'], {'feitas': 1, 'total': 2})

    def test_linha_nao_informada_pelo_banco(self):
        journal, *_ = self._cenario_base()
        self._linha(journal, 30.0, '2026-09-10', 'DEPOSITO DIGITADO')
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        self.assertAlmostEqual(res['diferenca'], -30.0)
        self.assertAlmostEqual(res['explicacao']['nao_conciliadas'], -30.0)
        self.assertEqual(res['contagens']['nao_conciliadas'], 1)
        self.assertExplicado(res)

    def test_lancamento_sem_extrato(self):
        journal, *_ = self._cenario_base()
        self._lancamento_banco(journal, -80.0, data='2026-09-12', rotulo='Transfer booked twice')
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        self.assertAlmostEqual(res['diferenca'], 80.0)
        self.assertAlmostEqual(res['explicacao']['sem_extrato'], -920.0)
        self.assertEqual(res['contagens']['sem_extrato'], 2)
        self.assertEqual(res['excecoes']['sem_extrato']['n'], 2)
        self.assertExplicado(res)

    def test_duplicata_suspeita(self):
        journal = self._diario()
        self._lancamento_banco(journal, 1000.0)
        l1 = self._linha(journal, 200.0, '2026-09-02', 'PIX RECEBIDO CLIENTE')
        l2 = self._linha(journal, -50.0, '2026-09-05', 'TARIFA PACOTE')
        dup = self._linha(journal, 200.0, '2026-09-02', 'PIX REC CLIENTE',
                          gzc_possivel_duplicata=True)
        # The bank informs 1150: the duplicate is in the statement but not at the bank.
        self._extrato(l1 | l2 | dup, 1000.0, 1150.0)
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        self.assertAlmostEqual(res['diferenca'], -200.0)
        self.assertAlmostEqual(res['explicacao']['duplicadas_suspeitas'], -200.0)
        self.assertEqual(res['excecoes']['possiveis_duplicatas'], {'n': 1, 'valor': 200.0})
        self.assertExplicado(res)

    def test_tres_causas_juntas_e_linha_fora_do_razao(self):
        journal = self._diario()
        self._lancamento_banco(journal, 1000.0)
        l1 = self._linha(journal, 200.0, '2026-09-02', 'PIX RECEBIDO CLIENTE')
        l2 = self._linha(journal, -50.0, '2026-09-05', 'TARIFA PACOTE')
        l3 = self._linha(journal, -70.0, '2026-09-06', 'BOLETO PAGO')
        dup = self._linha(journal, -50.0, '2026-09-05', 'TARIFA PCT', gzc_possivel_duplicata=True)
        self._extrato(l1 | l2 | l3 | dup, 1000.0, 1080.0)
        self._linha(journal, 30.0, '2026-09-10', 'DEPOSITO DIGITADO')
        self._lancamento_banco(journal, -80.0, data='2026-09-12')
        # The move of an informed line reset to draft (defect D-8): in the bank, not in the ledger.
        l3.move_id.button_draft()
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        self.assertAlmostEqual(res['explicacao']['nao_conciliadas'], -30.0)
        self.assertAlmostEqual(res['explicacao']['sem_extrato'], -920.0)
        self.assertAlmostEqual(res['explicacao']['duplicadas_suspeitas'], 50.0)
        self.assertAlmostEqual(res['explicacao']['fora_do_razao'], -70.0)
        # banco 1080; ledger 1000 − 80 + 200 − 50 − 50 + 30 = 1050 → +30
        self.assertAlmostEqual(res['diferenca'], 30.0)
        self.assertExplicado(res)

    def test_lacuna_entre_arquivos_fica_no_nao_explicado(self):
        journal, extrato, *_ = self._cenario_base()
        extrato.balance_end_real = 1160.0
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        self.assertAlmostEqual(res['diferenca'], 10.0)
        self.assertExplicado(res, nao_explicado=10.0)

    def test_linhas_anteriores_ao_primeiro_extrato_entram_no_saldo_inicial(self):
        journal = self._diario()
        antiga = self._linha(journal, 1000.0, '2026-08-20', 'APORTE')
        self.conciliar_linha(antiga)
        l1 = self._linha(journal, 200.0, '2026-09-02')
        self._extrato(l1, 1000.0, 1200.0)
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        self.assertEqual(res['diferenca'], 0.0)
        self.assertEqual(res['explicacao']['saldo_inicial'], 0.0)
        self.assertExplicado(res)

    def test_corte_por_data(self):
        journal, *_ = self._cenario_base()
        l3 = self._linha(journal, 500.0, '2026-10-03')
        self._extrato(l3, 1150.0, 1650.0, nome='OUT')
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        self.assertEqual((res['banco'], res['sistema'], res['diferenca']), (1150.0, 1150.0, 0.0))
        res = svc_saldo.saldo(self.env, journal, '2026-10-31')
        self.assertEqual((res['banco'], res['sistema'], res['diferenca']), (1650.0, 1650.0, 0.0))
        self.assertExplicado(res)

    def test_sem_saldo_informado(self):
        journal = self._diario()
        self._linha(journal, 10.0, '2026-09-02')
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        self.assertTrue(res['sem_saldo_informado'])
        self.assertIsNone(res['banco'])
        self.assertIsNone(res['diferenca'])
        self.assertEqual(res['sistema'], 10.0)

    def test_saldo_da_importacao_sem_extrato(self):
        journal = self._diario()
        self._lancamento_banco(journal, 1000.0)
        imp = self.env['gzc.importacao'].sudo().create({
            'journal_id': journal.id, 'nome_arquivo': 'legado.ofx', 'sha256': 'a' * 64,
            'formato': 'legado', 'data_inicio': '2026-09-01', 'data_fim': '2026-09-30',
            'saldo_inicial_arquivo': 1000.0, 'saldo_final_arquivo': 1150.0})
        self._linha(journal, 200.0, '2026-09-02', gzc_importacao_id=imp.id)
        self._linha(journal, -50.0, '2026-09-05', gzc_importacao_id=imp.id)
        self._linha(journal, 30.0, '2026-09-10', 'DIGITADA')
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        self.assertEqual(res['fonte_saldo'], 'importacao')
        self.assertEqual(res['banco'], 1150.0)
        self.assertAlmostEqual(res['explicacao']['nao_conciliadas'], -30.0)
        self.assertExplicado(res)

    def test_excecoes_e_progresso(self):
        journal, extrato, l1, l2 = self._cenario_base()
        hoje = fields.Date.context_today(self.env.user)
        velha = self._linha(journal, -40.0, '2026-08-01', 'PENDENTE ANTIGA')
        adiada = self._linha(journal, -15.0, '2026-09-20', 'ADIADA',
                             gzc_adiada_ate=hoje + timedelta(days=5), gzc_adiada_motivo='Waiting')
        auditoria.registrar_decisao(self.env, statement_line_id=l1.id, acao='lancar',
                                    resultado='manual', canal='ui', chave='k1', revisar=True,
                                    motivo_revisar='Above policy')
        res = svc_saldo.saldo(self.env, journal, '2026-09-30')
        exc = res['excecoes']
        self.assertEqual(exc['pendentes_30d'], {'n': 1, 'valor': -40.0})
        self.assertEqual(exc['adiadas'], {'n': 1, 'valor': -15.0})
        self.assertEqual(exc['revisar'], {'n': 1})
        self.assertEqual(res['progresso'], {'feitas': 1, 'total': 3})
        reg = svc_saldo.registros_excecoes(self.env, journal, '2026-09-30')
        self.assertEqual(reg['pendentes_30d'], velha)
        self.assertEqual(reg['adiadas'], adiada)
        linhas = self.env['account.bank.statement.line'].search(
            svc_saldo.dominio_linhas_excecao(journal, fields.Date.to_date('2026-09-30')))
        self.assertEqual(linhas, l2 | velha | adiada)
        self.assertExplicado(res)

    def test_multiempresa_cada_diario_na_sua_empresa(self):
        journal_a, *_ = self._cenario_base('A')
        journal_b = self._diario('B')
        self._linha(journal_b, 99.0, '2026-09-03')
        self._lancamento_banco(journal_a, -80.0, data='2026-09-12')
        res_b = svc_saldo.saldo(self.env, journal_b, '2026-09-30')
        self.assertEqual(res_b['sistema'], 99.0)
        self.assertEqual(res_b['excecoes']['sem_extrato']['n'], 0)
        res_a = svc_saldo.saldo(self.env, journal_a, '2026-09-30')
        self.assertAlmostEqual(res_a['diferenca'], 80.0)

    def test_relatorio_do_mes(self):
        journal, *_ = self._cenario_base()
        self._linha(journal, 30.0, '2026-09-10', 'DEPOSITO DIGITADO')
        action = journal.action_gzc_relatorio_mes()
        self.assertEqual(action['res_model'], 'gzc.relatorio.mes')
        wiz = self.env['gzc.relatorio.mes'].with_context(action['context']).create(
            {'mes': '2026-09-15'})
        self.assertEqual(wiz.journal_id, journal)
        self.assertEqual((wiz.data_de, wiz.data_ate),
                         (fields.Date.to_date('2026-09-01'), fields.Date.to_date('2026-09-30')))
        html = self.env['ir.actions.report']._render_qweb_html(
            'gz_conciliacao.report_gzc_conciliacao', wiz.ids)[0].decode()
        self.assertIn('Explanation of the difference', html)
        self.assertIn('Statement lines not yet informed by the bank', html)
        self.assertIn(journal.name, html)
        acao = wiz.action_imprimir()
        # Companies without a document layout get the layout configurator first (core).
        acao = acao.get('context', {}).get('report_action', acao) if 'report_name' not in acao \
            else acao
        self.assertEqual(acao['report_name'], 'gz_conciliacao.report_gzc_conciliacao')
        lista = wiz.action_excecoes()
        self.assertEqual(len(self.env['account.bank.statement.line'].search(lista['domain'])), 2)
        self.assertEqual(len(self.env['account.move.line'].search(wiz.action_sem_extrato()['domain'])), 1)


@tagged('post_install', '-at_install')
class TestMetricas(SaldoCommon):
    """Scenario in company D, counted by hand (see the comments)."""

    def _decisao(self, empresa, resultado, faixa=False, exibicao=False, canal='ui', **vals):
        self._n += 1
        vals = dict(vals, company_id=empresa.id, acao='lancar', resultado=resultado, canal=canal,
                    faixa=faixa, exibicao=exibicao, chave=f'm{self._n}')
        if canal == 'legado':
            # Legacy rows are written only by the bridge migration (the service refuses them).
            return self.env['gzc.decisao'].sudo().create(vals)
        return auditoria.registrar_decisao(self.env, **vals)

    def _desfazer(self, decisao):
        return self._decisao(decisao.company_id, 'desfeita', decisao_desfeita_id=decisao.id)

    def test_quatro_metricas_contra_contagem_manual(self):
        D = self.empresas['D']
        # Green (faixa verde, shown Ready): 10 effective decisions.
        verdes_ok = [self._decisao(D, 'aceitou', 'verde', 'pronto') for _ in range(5)]
        auto_ok = [self._decisao(D, 'aceitou', 'verde', 'pronto', canal='auto') for _ in range(2)]
        auto_desfeita = self._decisao(D, 'aceitou', 'verde', 'pronto', canal='auto')
        self._decisao(D, 'ajustou', 'verde', 'pronto')
        self._decisao(D, 'ajustou', 'verde', 'confira')        # green outside the policy
        self._desfazer(auto_desfeita)
        # Check (exibicao confira, blue band): 3 more effective decisions.
        self._decisao(D, 'aceitou', 'azul', 'confira')
        confira_desfeita = self._decisao(D, 'aceitou', 'azul', 'confira')
        self._desfazer(confira_desfeita)
        self._decisao(D, 'ajustou', 'azul', 'confira')
        # Without suggestion: 3 manual.
        for _ in range(3):
            self._decisao(D, 'manual')
        # Outside the metrics: legacy channel and another company.
        self._decisao(D, 'aceitou', 'verde', 'pronto', canal='legado')
        self._decisao(self.empresas['E'], 'aceitou', 'verde', 'pronto')
        # Pending lines of D: 5, 40 and 60 days old; one reconciled line ignored.
        hoje = fields.Date.context_today(self.env.user)
        journal = self.dados['D']['default_journal_bank']
        for dias in (5, 40, 60):
            self._linha(journal, 10.0, hoje - timedelta(days=dias))
        self.conciliar_linha(self._linha(journal, 10.0, hoje - timedelta(days=90)))

        m = auditoria.metricas(self.env, [D.id], {'de': hoje - timedelta(days=30), 'ate': hoje})
        # Manual count:
        #   green: 10 (5 ok + 2 auto ok + 1 auto undone + 2 adjusted); right = 7 → 70.0
        #   check (exibicao confira): 4 (1 green adjusted + 3 blue); right = 1 → 25.0
        #   effective total = 10 + 3 + 3 = 16; accepted = 5 + 2 + 1 + 2 = 10 → 62.5
        #   automatic = 3 / 16 → 18.8 (18.75 rounded); 1 undone
        self.assertEqual(m['precisao_verde'], 70.0)
        self.assertEqual(m['precisao_confira'], 25.0)
        self.assertEqual(m['um_clique'], 62.5)
        self.assertEqual(m['automatico'], {'pct': 18.8, 'desfeitas': 1})
        self.assertEqual(m['pendencias_idade'], {'p50': 40, 'mais_30d': 2})
        self.assertEqual(m['disjuntor'], {D.id: False})
        self.assertEqual(m['contagens']['decisoes'], 16)
        self.assertEqual(len(verdes_ok) + len(auto_ok), 7)

    def test_sem_decisoes_devolve_none(self):
        m = auditoria.metricas(self.env, self.empresas['C'], {})
        self.assertIsNone(m['precisao_verde'])
        self.assertIsNone(m['um_clique'])
        self.assertEqual(m['automatico'], {'pct': None, 'desfeitas': 0})


@tagged('post_install', '-at_install')
class TestDisjuntor(SaldoCommon):

    def _verdes(self, empresa, n_ok, n_erro, desfazer=0):
        Decisao = auditoria.registrar_decisao
        feitas = []
        for i in range(n_ok + n_erro):
            SaldoCommon._n += 1
            feitas.append(Decisao(self.env, company_id=empresa.id, acao='lancar', canal='lote',
                                  resultado='aceitou' if i < n_ok else 'ajustou', faixa='verde',
                                  exibicao='pronto', chave=f'dj{SaldoCommon._n}'))
        for decisao in feitas[:desfazer]:
            SaldoCommon._n += 1
            Decisao(self.env, company_id=empresa.id, acao='lancar', canal='ui',
                    resultado='desfeita', decisao_desfeita_id=decisao.id,
                    chave=f'dj{SaldoCommon._n}')
        return feitas

    def test_liga_com_50_decisoes_e_precisao_abaixo_de_98(self):
        A, B = self.empresas['A'], self.empresas['B']
        self._verdes(A, 48, 2)                      # 96 %
        self._verdes(B, 49, 0)                      # 100 %, too few anyway
        self.assertTrue(auditoria.disjuntor_ativo(A))
        self.assertFalse(auditoria.disjuntor_ativo(B))
        estados = auditoria.atualizar_disjuntores(self.env(su=True), A | B)
        self.assertEqual(estados, {A.id: True, B.id: False})
        self.assertTrue(A.gzc_disjuntor_ativo)
        self.assertFalse(B.gzc_disjuntor_ativo)
        self.assertEqual(auditoria.metricas(self.env, A | B, {})['disjuntor'],
                         {A.id: True, B.id: False})

    def test_nao_liga_abaixo_do_minimo(self):
        A = self.empresas['A']
        self._verdes(A, 0, 49)
        self.assertFalse(auditoria.disjuntor_ativo(A))

    def test_desfeita_conta_como_erro(self):
        A = self.empresas['A']
        self._verdes(A, 50, 0, desfazer=2)          # 48 / 50 = 96 %
        self.assertTrue(auditoria.disjuntor_ativo(A))

    def test_desliga_ao_normalizar(self):
        A = self.empresas['A']
        self._verdes(A, 48, 2)
        Su = self.env(su=True)
        auditoria.atualizar_disjuntores(Su, A)
        self.assertTrue(A.gzc_disjuntor_ativo)
        self._verdes(A, 100, 0)                     # 148 / 150 = 98.67 %
        auditoria.atualizar_disjuntores(Su, A)
        self.assertFalse(A.gzc_disjuntor_ativo)

    def test_janela_de_30_dias(self):
        A = self.empresas['A']
        antigas = self._verdes(A, 0, 50)
        self.env.cr.execute("UPDATE gzc_decisao SET create_date = now() - interval '40 days' "
                            "WHERE id IN %s", [tuple(d.id for d in antigas)])
        self.env['gzc.decisao'].invalidate_model(['create_date'])
        self.assertFalse(auditoria.disjuntor_ativo(A))

    def test_respeita_politica_da_empresa(self):
        A = self.empresas['A']
        self._verdes(A, 18, 2)                      # 90 % over 20 decisions
        self.assertFalse(auditoria.disjuntor_ativo(A))
        A.sudo().write({'gzc_disjuntor_min': 20, 'gzc_precisao_min': 85.0})
        self.assertFalse(auditoria.disjuntor_ativo(A))
        A.sudo().write({'gzc_precisao_min': 95.0})
        self.assertTrue(auditoria.disjuntor_ativo(A))

    def test_ao_ligar_derruba_prontos_e_dispara_sugestoes(self):
        A = self.empresas['A']
        linha = self.criar_linha('A', -20.0)
        outra = self.criar_linha('B', -20.0)
        Sugestao = self.env['gzc.sugestao'].sudo()
        pronta = Sugestao.create({'statement_line_id': linha.id, 'acao': 'lancar',
                                  'faixa_motor': 'verde', 'exibicao': 'pronto', 'pronto': True})
        pronta_b = Sugestao.create({'statement_line_id': outra.id, 'acao': 'lancar',
                                    'faixa_motor': 'verde', 'exibicao': 'pronto', 'pronto': True})
        self._verdes(A, 48, 2)
        cron = self.env.ref('gz_conciliacao.gzc_cron_sugerir_pendentes')
        with patch.object(type(cron), '_trigger', autospec=True) as disparo:
            auditoria.atualizar_disjuntores(self.env(su=True), A | self.empresas['B'])
        self.assertFalse(pronta.exists())
        self.assertTrue(pronta_b.exists())
        self.assertEqual(disparo.call_count, 1)

    def test_cron_declarado_e_chama_o_servico(self):
        cron = self.env.ref('gz_conciliacao.gzc_cron_disjuntor_diario')
        self.assertEqual(cron.model_id.model, 'res.company')
        self.assertEqual((cron.interval_number, cron.interval_type), (1, 'days'))
        self.assertIn('_cron_gzc_disjuntor_diario', cron.code)
        A = self.empresas['A']
        self._verdes(A, 48, 2)
        estados = self.env['res.company'].sudo()._cron_gzc_disjuntor_diario()
        self.assertTrue(estados[A.id])
        self.assertTrue(A.gzc_disjuntor_ativo)
