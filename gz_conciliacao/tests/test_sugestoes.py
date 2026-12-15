# -*- coding: utf-8 -*-
"""T9 — context and suggestion orchestration (decisao_admin §2.8, §3.5; V10)."""
from datetime import date

from odoo import Command
from odoo.tests import tagged

from odoo.addons.gz_conciliacao import motor as pacote_motor
from odoo.addons.gz_conciliacao.motor import tipos
from odoo.addons.gz_conciliacao.services import contexto as svc_contexto
from odoo.addons.gz_conciliacao.services import sugestoes as svc_sugestoes

from .test_candidatos import CNPJ, CNPJ_LIMPO, DIA, CenarioT9


class MotorFalso:
    """Records every call; proposes the first sign-compatible candidate of equal value."""

    def __init__(self):
        self.chamadas = []

    def __call__(self, linhas, candidatos, regras, padroes, pares, config,
                 linhas_contraparte=(), reservas=()):
        self.chamadas.append(dict(linhas=linhas, candidatos=candidatos, regras=regras,
                                  padroes=padroes, pares=pares, config=config,
                                  linhas_contraparte=linhas_contraparte, reservas=reservas))
        reservados = {aml for aml, _linha, _k in reservas}
        saida = []
        for linha in linhas:
            if linha.conciliada or (linha.adiada_ate and linha.adiada_ate > config.hoje):
                continue
            cand = next((c for c in candidatos if c.residual == linha.valor
                         and c.aml_id not in reservados), None)
            if cand is None:
                continue
            reservados.add(cand.aml_id)
            saida.append(tipos.Sugestao(
                linha_id=linha.id, acao='casar', faixa='verde', exibicao='pronto',
                camada='L2_documento', alvo=tipos.Alvo(aml_ids=(cand.aml_id,)),
                valor=linha.valor,
                evidencias=(tipos.Evidencia(codigo='cnpj_igual', forca='forte'),)))
        return saida


@tagged('post_install', '-at_install', 'gzc_t9')
class TestContexto(CenarioT9):

    def test_config_empresa(self):
        empresa = self.empresas['B'].sudo()
        conta = self.dados['B']['default_account_expense']
        empresa.write({'gzc_tol_valor': 0.02, 'gzc_dif_abs': 1.5, 'gzc_dif_pct': 0.5,
                       'gzc_janela_antes': 60, 'gzc_teto_pronto': 3000.0,
                       'gzc_conta_tarifa_id': conta.id, 'vat': CNPJ})
        config = svc_contexto.config_empresa(empresa)
        self.assertEqual((config.company_id, config.tol_valor, config.dif_abs, config.dif_pct_bp,
                          config.janela_antes, config.janela_depois, config.teto_pronto),
                         (empresa.id, 2, 150, 50, 60, 30, 300000))
        self.assertEqual(config.conta_diferenca('tarifa'), conta.id)
        self.assertIsNone(config.conta_diferenca('juros_pagos'))
        self.assertEqual(config.documentos_empresa, (CNPJ_LIMPO,))
        self.assertIsInstance(config.hoje, date)
        # The fingerprint hash ignores the day but follows the policy.
        h1 = svc_contexto.hash_config(config)
        empresa.gzc_teto_pronto = 4000.0
        self.assertNotEqual(svc_contexto.hash_config(svc_contexto.config_empresa(empresa)), h1)

    def test_regras_compiladas_e_sem_condicao_ignorada(self):
        empresa = self.empresas['A']
        conta = self.dados['A']['default_account_expense']
        Modelo = self.env['account.reconcile.model']
        tarifa = Modelo.create({
            'name': 'Tarifa', 'company_id': empresa.id, 'sequence': 5,
            'match_label': 'contains', 'match_label_param': 'TARIFA', 'gzc_sentido': 'saida',
            'match_amount': 'lower', 'match_amount_max': 50.0,
            'line_ids': [Command.create({'account_id': conta.id, 'amount_type': 'percentage',
                                         'amount_string': '100', 'label': 'Tarifa'})],
        })
        Modelo.create({'name': 'Sem condicao', 'company_id': empresa.id,
                       'line_ids': [Command.create({'account_id': conta.id})]})
        Modelo.sudo().create({'name': 'Outra empresa', 'company_id': self.empresas['C'].id,
                       'match_label': 'contains', 'match_label_param': 'TARIFA',
                       'line_ids': [Command.create({
                           'account_id': self.dados['C']['default_account_expense'].id})]})
        regras = svc_contexto.regras_empresa(self.env, empresa)
        nossas = [r for r in regras if r.id == tarifa.id]
        self.assertEqual(len(nossas), 1)
        regra = nossas[0]
        self.assertIsInstance(regra, tipos.RegraCompilada)
        self.assertEqual((regra.sentido, regra.match_label, regra.match_label_param,
                          regra.match_amount, regra.match_amount_max, regra.destino),
                         ('saida', 'contains', 'TARIFA', 'lower', 5000, 'sugerir'))
        self.assertEqual(regra.linhas[0].account_id, conta.id)
        self.assertTrue(regra.write_date)
        self.assertNotIn('Sem condicao', [r.nome for r in regras])
        self.assertTrue(all(r.company_id == empresa.id for r in regras))
        self.assertEqual([r.id for r in regras],
                         [r.id for r in sorted(regras, key=lambda r: (r.sequence, r.id))])

    def test_padroes_e_pares(self):
        a, b, c = (self.empresas[s] for s in 'ABC')
        padrao = self.env['gzc.padrao'].sudo().create({
            'company_id': a.id, 'sentido': 'saida', 'tipo': 'classificacao',
            'tipo_chave': 'texto', 'chave': 'POSTO SAO JOSE',
            'destino_account_id': self.dados['A']['default_account_expense'].id,
        })
        self.env['gzc.padrao'].sudo().create({
            'company_id': b.id, 'sentido': 'saida', 'tipo': 'classificacao',
            'tipo_chave': 'texto', 'chave': 'POSTO SAO JOSE',
            'destino_account_id': self.dados['B']['default_account_expense'].id,
        })
        padroes = svc_contexto.padroes_empresa(self.env, a)
        self.assertIn(padrao.id, [p.id for p in padroes])
        self.assertTrue(all(isinstance(p, tipos.PadraoInfo) and p.company_id == a.id
                            for p in padroes))
        b.sudo().vat = CNPJ
        Par = self.env['gzc.par.empresa'].sudo()
        Par.create([
            {'company_id': a.id, 'company_par_id': b.id, 'active': True,
             'account_id': self.dados['A']['default_account_revenue'].id},
            {'company_id': b.id, 'company_par_id': a.id, 'active': True,
             'account_id': self.dados['B']['default_account_revenue'].id},
        ])
        pares = svc_contexto.pares_empresa(self.env, a)
        self.assertEqual([(p.company_id, p.company_par_id, p.documento) for p in pares],
                         [(a.id, b.id, CNPJ_LIMPO)])
        self.assertNotIn(c.id, [p.company_par_id for p in pares])

    def test_linhas_contraparte(self):
        a, b = self.empresas['A'], self.empresas['B']
        Par = self.env['gzc.par.empresa'].sudo()
        Par.create([
            {'company_id': a.id, 'company_par_id': b.id, 'active': True,
             'account_id': self.dados['A']['default_account_revenue'].id},
            {'company_id': b.id, 'company_par_id': a.id, 'active': True,
             'account_id': self.dados['B']['default_account_revenue'].id},
        ])
        caixa_a = self.dados['A']['default_journal_cash']
        saida = self.criar_linha('A', valor=-500.0, data='2026-09-10')
        mesma_empresa = self.criar_linha('A', valor=500.0, data='2026-09-11',
                                         journal_id=caixa_a.id)
        par_b = self.criar_linha('B', valor=500.0, data='2026-09-09')
        longe = self.criar_linha('B', valor=500.0, data='2026-09-20')
        nao_pareada = self.criar_linha('C', valor=500.0, data='2026-09-10')
        mesmo_sinal = self.criar_linha('B', valor=-500.0, data='2026-09-10')
        ctx = svc_contexto.carregar(self.env, a, self._snap(saida))
        ids = [l.id for l in ctx.linhas_contraparte]
        self.assertIn(mesma_empresa.id, ids)
        self.assertIn(par_b.id, ids)
        for fora in (longe, nao_pareada, mesmo_sinal, saida):
            self.assertNotIn(fora.id, ids)
        # A user without company B does not see B's lines (no sudo).
        usuario = self.criar_usuario('gzc_t9_so_a', 'gz_conciliacao.group_gzc_operador')
        env_a = self.env(user=usuario, context=dict(allowed_company_ids=[a.id]))
        ctx = svc_contexto.carregar(env_a, a.with_env(env_a), self._snap(saida.with_env(env_a)))
        ids = [l.id for l in ctx.linhas_contraparte]
        self.assertIn(mesma_empresa.id, ids)
        self.assertNotIn(par_b.id, ids)

    @staticmethod
    def _snap(linha):
        from odoo.addons.gz_conciliacao.services import snapshot
        return snapshot.de_registros(linha)[1]


@tagged('post_install', '-at_install', 'gzc_t9')
class TestSugestoes(CenarioT9):

    def recalcular(self, linhas, motor=None, env=None):
        motor = motor or MotorFalso()
        env = env or self.env
        resumo = svc_sugestoes._recalcular(env, [('id', 'in', linhas.ids)], motor=motor)
        return motor, resumo

    def sugestao(self, linha):
        return self.env['gzc.sugestao'].search([('statement_line_id', '=', linha.id)])

    def test_grava_upsert_e_impressao(self):
        titulo = self.titulo('A', 250.0)
        linha = self.criar_linha('A', valor=250.0, texto='PIX %s' % CNPJ)
        sem_par = self.criar_linha('A', valor=13.0)
        motor, resumo = self.recalcular(linha | sem_par)
        self.assertEqual(len(motor.chamadas), 1)
        self.assertEqual(resumo['sugestoes'], 2)
        sug = self.sugestao(linha)
        self.assertEqual((sug.acao, sug.faixa_motor, sug.exibicao, sug.pronto, sug.camada),
                         ('casar', 'verde', 'pronto', True, 'L2_documento'))
        self.assertEqual(sug.aml_ids, titulo)
        self.assertEqual(sug.versao_motor, pacote_motor.VERSAO_MOTOR)
        self.assertEqual(len(sug.impressao), 40)
        self.assertEqual(sug.dados['impressao'], sug.impressao)
        self.assertEqual(sug.dados['alvo']['aml_ids'], [titulo.id])
        self.assertEqual(svc_sugestoes.impressao_vigente(self.env, sug), sug.impressao)
        # A pending line the engine left without output still gets a record (cron progress).
        vazio = self.sugestao(sem_par)
        self.assertEqual((vazio.acao, vazio.exibicao), ('nenhuma', 'sem'))
        # Upsert: recalculating keeps one record per line.
        self.recalcular(linha | sem_par)
        self.assertEqual(len(self.env['gzc.sugestao'].search(
            [('statement_line_id', 'in', (linha | sem_par).ids)])), 2)

    def test_impressao_muda_com_residual_e_politica(self):
        titulo = self.titulo('A', 250.0)
        linha = self.criar_linha('A', valor=250.0)
        self.recalcular(linha)
        sug = self.sugestao(linha)
        original = sug.impressao
        self.empresas['A'].sudo().gzc_teto_pronto = 100.0
        self.assertNotEqual(svc_sugestoes.impressao_vigente(self.env, sug), original)
        self.empresas['A'].sudo().gzc_teto_pronto = 5000.0
        self.assertEqual(svc_sugestoes.impressao_vigente(self.env, sug), original)
        # Partial payment of the reserved item changes its residual.
        parcial = self.criar_linha('A', valor=50.0)
        _liq, susp, _o = parcial.sudo()._seek_for_lines()
        parcial.move_id.with_context(skip_readonly_check=True).write({
            'line_ids': [Command.update(susp.id, {'account_id': titulo.account_id.id,
                                                  'partner_id': titulo.partner_id.id})]})
        _liq, _susp, outras = parcial.sudo()._seek_for_lines()
        (outras | titulo).reconcile()
        titulo.invalidate_recordset(['amount_residual'])
        self.assertAlmostEqual(titulo.amount_residual, 200.0)
        self.assertNotEqual(svc_sugestoes.impressao_vigente(self.env, sug), original)
        self.assertEqual(svc_sugestoes.impressao(1, 100, [(3, 5), (2, 4)], '', 'v', 'h'),
                         svc_sugestoes.impressao(1, 100, [(2, 4), (3, 5)], '', 'v', 'h'))

    def test_reservas_de_outras_linhas(self):
        titulo = self.titulo('A', 90.0)
        primeira = self.criar_linha('A', valor=90.0, data='2026-09-08')
        segunda = self.criar_linha('A', valor=90.0, data='2026-09-09')
        self.recalcular(primeira)
        self.assertEqual(self.sugestao(primeira).aml_ids, titulo)
        motor, _r = self.recalcular(segunda)
        reservas = motor.chamadas[0]['reservas']
        self.assertEqual(len(reservas), 1)
        aml_id, linha_id, k = reservas[0]
        self.assertEqual((aml_id, linha_id), (titulo.id, primeira.id))
        self.assertEqual(k[0], tipos.ordem_camada('L2_documento'))
        self.assertEqual(k[-1], primeira.id)
        # The fake engine respects the reservation: the second line gets nothing.
        self.assertFalse(self.sugestao(segunda).aml_ids)
        # A line of the batch does not reserve against itself.
        motor, _r = self.recalcular(primeira | segunda)
        self.assertEqual(motor.chamadas[0]['reservas'], ())

    def test_conciliada_e_adiada_ficam_sem_sugestao(self):
        linha = self.criar_linha('A', valor=40.0)
        self.recalcular(linha)
        self.assertTrue(self.sugestao(linha))
        self.conciliar_linha(linha)
        self.recalcular(linha)
        self.assertFalse(self.sugestao(linha))
        adiada = self.criar_linha('A', valor=41.0, gzc_adiada_ate='2099-01-01')
        self.recalcular(adiada)
        self.assertFalse(self.sugestao(adiada))

    def test_uma_chamada_por_empresa_e_contexto_completo(self):
        self.titulo('A', 10.0)
        self.titulo('B', 10.0)
        linhas = self.criar_linha('A', valor=10.0) | self.criar_linha('B', valor=10.0) \
            | self.criar_linha('A', valor=11.0, data='2026-09-01')
        motor, _r = self.recalcular(linhas)
        self.assertEqual(len(motor.chamadas), 2)
        for chamada in motor.chamadas:
            cid = chamada['config'].company_id
            self.assertTrue(all(l.company_id == cid for l in chamada['linhas']))
            self.assertTrue(all(c.company_id == cid for c in chamada['candidatos']))
            datas = [(l.data, l.id) for l in chamada['linhas']]
            self.assertEqual(datas, sorted(datas))
            self.assertIsInstance(chamada['config'], tipos.ConfigEmpresa)

    def test_recalcular_publico_por_diario(self):
        journal = self.dados['A']['default_journal_bank']
        linha = self.criar_linha('A', valor=33.0)
        outra = self.criar_linha('B', valor=33.0)
        original = svc_sugestoes._motor_real
        svc_sugestoes._motor_real = lambda: MotorFalso()
        try:
            resumo = svc_sugestoes.recalcular(self.env, journal=journal)
        finally:
            svc_sugestoes._motor_real = original
        self.assertGreaterEqual(resumo['linhas'], 1)
        self.assertTrue(self.sugestao(linha))
        self.assertFalse(self.sugestao(outra))

    def test_consultas_constantes_no_tamanho_do_lote(self):
        """Writing is batched: 20 or 200 lines cost the same number of queries."""
        journal = self.dados['A']['default_journal_bank']

        def medir(n, dia):
            linhas = self.StLine.sudo().create([{
                'journal_id': journal.id, 'date': dia, 'payment_ref': 'PIX %s' % i,
                'amount': 1000.0 + i} for i in range(n)]).sudo(False)
            self.env.flush_all()
            self.env.invalidate_all()
            n0 = self.cr.sql_log_count
            self.recalcular(linhas)
            self.env.flush_all()
            return self.cr.sql_log_count - n0

        pequeno = medir(20, '2026-09-10')
        grande = medir(200, '2026-09-11')
        self.assertLessEqual(grande, pequeno + 2, "%s vs %s queries" % (grande, pequeno))


@tagged('post_install', '-at_install', 'gzc_t9')
class TestCronSugerir(CenarioT9):

    def test_cron_declarado(self):
        cron = self.env.ref('gz_conciliacao.gzc_cron_sugerir_pendentes')
        self.assertEqual(cron._name, 'ir.cron')
        self.assertEqual(cron.code.strip(), 'model._cron_gzc_sugerir_pendentes()')
        self.assertEqual(cron.model_id.model, 'gzc.sugestao')
        self.assertEqual((cron.interval_number, cron.interval_type), (1, 'hours'))

    def test_lote_e_marca_dagua(self):
        Sugestao = self.env['gzc.sugestao'].sudo()  # the cron runs as superuser
        linhas = self.criar_linha('A', valor=71.0) | self.criar_linha('C', valor=72.0)
        original = svc_sugestoes._motor_real
        svc_sugestoes._motor_real = lambda: MotorFalso()
        try:
            feitas, restantes, ids = Sugestao._gzc_sugerir_lote(limite=500)
            self.assertTrue(set(linhas.ids) <= set(ids))
            self.assertEqual(restantes, 0)
            self.assertEqual(len(Sugestao.search([('statement_line_id', 'in', linhas.ids)])), 2)
            # Up to date: nothing to do.
            _f, _r, ids = Sugestao._gzc_sugerir_lote(limite=500)
            self.assertFalse(set(ids) & set(linhas.ids))
            # Pretend the suggestions are old: posting/reconciling after them moves the watermark.
            Sugestao.search([('statement_line_id', 'in', linhas.ids)]).write(
                {'calculada_em': '2000-01-01 00:00:00'})
            self.titulo('A', 5.0)
            _f, _r, ids = Sugestao._gzc_sugerir_lote(limite=500)
            self.assertIn(linhas[0].id, ids)
            # Another engine version is out of date too.
            Sugestao.search([('statement_line_id', '=', linhas[1].id)]).write(
                {'versao_motor': '0.0.0'})
            _f, _r, ids = Sugestao._gzc_sugerir_lote(limite=500)
            self.assertIn(linhas[1].id, ids)
            # Batch size is honoured and the remaining count reported.
            Sugestao.search([('statement_line_id', 'in', linhas.ids)]).unlink()
            feitas, restantes, ids = Sugestao._gzc_sugerir_lote(limite=1)
            self.assertEqual(feitas, 1)
            self.assertGreaterEqual(restantes, 1)
        finally:
            svc_sugestoes._motor_real = original


@tagged('post_install', '-at_install', 'gzc_t9')
class TestIntegracaoMotorReal(CenarioT9):
    """Open invoice + statement line with the same amount and the partner's CNPJ -> casar."""

    def test_fatura_e_linha_com_cnpj_casam(self):
        if getattr(pacote_motor, 'sugerir', None) is None:
            self.skipTest("motor.sugerir (T5) not available yet")
        titulo = self.titulo('A', 1181.25, vencimento=DIA)
        titulo_c = self.titulo('C', 1181.25, vencimento=DIA)
        linha = self.criar_linha('A', valor=1181.25, data=DIA.isoformat(),
                                 texto='PIX RECEBIDO %s ZETA ORTODONTIA' % CNPJ)
        resumo = svc_sugestoes.recalcular(self.env, linhas=linha)
        self.assertEqual(resumo['sugestoes'], 1)
        sug = self.env['gzc.sugestao'].search([('statement_line_id', '=', linha.id)])
        self.assertEqual(sug.acao, 'casar')
        self.assertEqual(sug.aml_ids, titulo)
        self.assertNotIn(titulo_c, sug.aml_ids)
        self.assertIn(sug.faixa_motor, ('verde', 'azul'))
        self.assertEqual(svc_sugestoes.impressao_vigente(self.env, sug), sug.impressao)

    def test_reserva_vencida_e_recalculada(self):
        """A stronger line (CNPJ) beats the stored "amount only" reservation of
        another line, which is recomputed and releases the item (§3.5)."""
        if getattr(pacote_motor, 'sugerir', None) is None:
            self.skipTest("motor.sugerir (T5) not available yet")
        titulo = self.titulo('A', 640.0, vencimento=DIA)
        so_valor = self.criar_linha('A', valor=640.0, data=DIA.isoformat(), texto='DEPOSITO')
        svc_sugestoes.recalcular(self.env, linhas=so_valor)
        Sugestao = self.env['gzc.sugestao']
        fraca = Sugestao.search([('statement_line_id', '=', so_valor.id)])
        self.assertEqual(fraca.aml_ids, titulo, fraca.dados)
        forte = self.criar_linha('A', valor=640.0, data=DIA.isoformat(),
                                 texto='PIX RECEBIDO %s ZETA ORTODONTIA' % CNPJ)
        resumo = svc_sugestoes.recalcular(self.env, linhas=forte)
        self.assertEqual(resumo['externas_recalculadas'], [so_valor.id])
        self.assertEqual(Sugestao.search([('statement_line_id', '=', forte.id)]).aml_ids, titulo)
        self.assertNotIn(titulo, Sugestao.search([('statement_line_id', '=', so_valor.id)]).aml_ids)
