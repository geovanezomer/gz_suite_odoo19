# -*- coding: utf-8 -*-
"""T13 — automatic application of Ready lines from automatic rules (decisao_admin §2.8 item 5).

Real engine (``sugestoes.recalcular``) and real kernel (``aplicador.aplicar``): a line is
applied without a human only when green + Ready + automatic rule + inside the policy + circuit
breaker off; the decision goes in channel ``auto`` inside one ``gzc.lote`` of type ``auto``.
"""
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import automaticas, sugestoes

from .common_gzc import GzcCommon


@tagged('post_install', '-at_install')
class TestAutomaticas(GzcCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env_todas = cls.env(context=dict(cls.env.context,
                                             allowed_company_ids=cls.todas_empresas.ids))
        Modelo = cls.env_todas['account.reconcile.model']
        cls.regras = {}
        for sigla in ('A', 'B'):
            empresa = cls.empresas[sigla]
            conta = cls.dados[sigla]['default_account_expense']
            cls.regras[sigla] = Modelo.with_company(empresa).create({
                'name': f'Bank fee {sigla}', 'company_id': empresa.id, 'sequence': 1,
                'trigger': 'auto_reconcile', 'match_label': 'contains',
                'match_label_param': 'TARIFA', 'gzc_sentido': 'saida',
                'line_ids': [Command.create({'account_id': conta.id, 'amount_type': 'percentage',
                                             'amount_string': '100', 'label': 'Bank fee'})],
            })
        cls.regra_manual = Modelo.with_company(cls.empresas['A']).create({
            'name': 'Parking', 'company_id': cls.empresas['A'].id, 'sequence': 2,
            'match_label': 'contains', 'match_label_param': 'ESTACIONAMENTO',
            'gzc_sentido': 'saida', 'gzc_destino': 'pronto',
            'line_ids': [Command.create({
                'account_id': cls.dados['A']['default_account_expense'].id,
                'amount_type': 'percentage', 'amount_string': '100', 'label': 'Parking'})],
        })

    # ------------------------------------------------------------ helpers
    def _linhas(self, *specs):
        linhas = self.env_todas['account.bank.statement.line']
        for sigla, valor, texto in specs:
            linhas |= self.criar_linha(sigla, valor, texto=texto)
        sugestoes.recalcular(self.env_todas, linhas=linhas)
        return linhas

    def _aplicar(self, sigla='A', env=None):
        env = env or self.env(su=True)
        return automaticas.aplicar_automaticas(env, self.empresas[sigla].with_env(env))

    def _decisoes(self, linha):
        return self.env_todas['gzc.decisao'].search([('statement_line_id', '=', linha.id)])

    # -------------------------------------------------------------- tests
    def test_sugestao_da_regra_automatica_e_verde_pronta(self):
        tarifa, = self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'))
        sug = tarifa.gzc_sugestao_id
        self.assertEqual((sug.acao, sug.faixa_motor, sug.exibicao, sug.regra_id),
                         ('lancar', 'verde', 'pronto', self.regras['A']))
        decisao = automaticas.decisao_da_sugestao(sug)
        self.assertEqual(decisao['acao'], 'lancar')
        self.assertEqual(decisao['rateio'][0]['account_id'],
                         self.dados['A']['default_account_expense'].id)
        self.assertEqual(decisao['rateio'][0]['valor'], 20.0)
        self.assertEqual(decisao['sugestao_impressao'], sug.impressao)

    def test_aplica_so_verde_pronto_de_regra_automatica(self):
        tarifa, estacionamento, pix = self._linhas(
            ('A', -20.0, 'TARIFA PACOTE SERVICOS'),
            ('A', -12.0, 'ESTACIONAMENTO CENTRAL'),
            ('A', 100.0, 'PIX RECEBIDO FULANO'))
        self.assertEqual(estacionamento.gzc_sugestao_id.exibicao, 'pronto')  # Ready, but manual rule
        res = self._aplicar()
        self.assertEqual(res['feitas'], [tarifa.id])
        self.assertFalse(res['puladas'])
        self.assertTrue(tarifa.is_reconciled)
        self.assertFalse(estacionamento.is_reconciled)
        self.assertFalse(pix.is_reconciled)
        decisao = self._decisoes(tarifa)
        self.assertEqual(len(decisao), 1)
        self.assertEqual((decisao.canal, decisao.resultado, decisao.faixa, decisao.exibicao,
                          decisao.regra_id, decisao.revisar),
                         ('auto', 'aceitou', 'verde', 'pronto', self.regras['A'], False))
        lote = decisao.lote_id
        self.assertEqual((lote.id, lote.tipo, lote.company_id), (res['lote_id'], 'auto',
                                                                  self.empresas['A']))
        self.assertEqual(lote.resumo_json, {'feitas': 1, 'puladas': 0})
        # The counterpart carries the rule (native reconcile model statistics count it).
        _liq, _susp, outras = tarifa._seek_for_lines()
        self.assertEqual(outras.reconcile_model_id, self.regras['A'])

    def test_respeita_teto_do_pronto(self):
        self.empresas['A'].sudo().gzc_teto_pronto = 10.0
        tarifa, = self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'))
        self.assertEqual(tarifa.gzc_sugestao_id.exibicao, 'confira')
        res = self._aplicar()
        self.assertEqual((res['feitas'], res['lote_id']), ([], False))
        self.assertFalse(tarifa.is_reconciled)

    def test_teto_reconferido_na_hora_de_aplicar(self):
        tarifa, = self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'))
        self.assertEqual(tarifa.gzc_sugestao_id.exibicao, 'pronto')
        self.empresas['A'].sudo().gzc_teto_pronto = 10.0   # policy changed, suggestion stale
        res = self._aplicar()
        self.assertEqual(res['feitas'], [])
        self.assertEqual([p['id'] for p in res['puladas']], [tarifa.id])
        self.assertFalse(tarifa.is_reconciled)
        self.assertFalse(self._decisoes(tarifa))

    def test_respeita_disjuntor(self):
        tarifa, = self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'))
        self.empresas['A'].sudo().gzc_disjuntor_ativo = True
        res = self._aplicar()
        self.assertEqual(res['bloqueado'], 'disjuntor')
        self.assertEqual((res['feitas'], res['lote_id']), ([], False))
        self.assertFalse(tarifa.is_reconciled)
        self.assertFalse(self.env_todas['gzc.lote'].search([('tipo', '=', 'auto')]))

    def test_sugestao_desatualizada_e_pulada(self):
        tarifa, = self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'))
        self.empresas['A'].sudo().gzc_dif_abs = 2.0       # policy hash → fingerprint changes
        res = self._aplicar()
        self.assertEqual([p['id'] for p in res['puladas']], [tarifa.id])
        self.assertFalse(tarifa.is_reconciled)

    def test_idempotente_rodando_duas_vezes(self):
        tarifa, tarifa2 = self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'),
                                       ('A', -7.5, 'TARIFA DOC'))
        res1 = self._aplicar()
        res2 = self._aplicar()
        self.assertEqual(sorted(res1['feitas']), sorted((tarifa | tarifa2).ids))
        self.assertEqual((res2['feitas'], res2['lote_id']), ([], False))
        self.assertEqual(len(self._decisoes(tarifa)), 1)
        self.assertEqual(len(self._decisoes(tarifa2)), 1)
        self.assertEqual(self.env_todas['gzc.lote'].search_count([('tipo', '=', 'auto')]), 1)

    def test_multiempresa(self):
        ta, tb = self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'),
                              ('B', -20.0, 'TARIFA PACOTE SERVICOS'))
        self.assertEqual(tb.gzc_sugestao_id.regra_id, self.regras['B'])
        res_a = self._aplicar('A')
        self.assertEqual(res_a['feitas'], [ta.id])
        self.assertFalse(tb.is_reconciled)
        res_b = self._aplicar('B')
        self.assertEqual(res_b['feitas'], [tb.id])
        self.assertEqual(self._decisoes(tb).lote_id.company_id, self.empresas['B'])
        self.assertEqual(self._decisoes(ta).lote_id.company_id, self.empresas['A'])
        self.assertNotEqual(res_a['lote_id'], res_b['lote_id'])

    def test_operador_nao_roda(self):
        operador = self.criar_usuario('gzc_op_auto', 'gz_conciliacao.group_gzc_operador')
        self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'))
        with self.assertRaises(AccessError):
            self._aplicar(env=self.env(user=operador))

    def test_gestor_roda(self):
        tarifa, = self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'))
        res = self._aplicar(env=self.env)                   # accountman is a Manager
        self.assertEqual(res['feitas'], [tarifa.id])
        self.assertEqual(self._decisoes(tarifa).user_id, self.env.user)

    def test_cron_declarado_e_aplica(self):
        cron = self.env.ref('gz_conciliacao.gzc_cron_aplicar_automaticas')
        self.assertEqual(cron.model_id.model, 'gzc.lote')
        self.assertIn('_cron_gzc_aplicar_automaticas', cron.code)
        ta, tb = self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'),
                              ('B', -20.0, 'TARIFA PACOTE SERVICOS'))
        Cron = type(self.env['ir.cron'])
        with patch.object(Cron, '_commit_progress', autospec=True, return_value=60.0):
            resumo = self.env['gzc.lote'].sudo()._cron_gzc_aplicar_automaticas()
        self.assertEqual(resumo, {self.empresas['A'].id: 1, self.empresas['B'].id: 1})
        self.assertTrue(ta.is_reconciled and tb.is_reconciled)

    def test_encadeado_ao_cron_de_sugestoes(self):
        """The suggestion job (T9) triggers the automatic job when a line is eligible."""
        Sugestao = type(self.env['gzc.sugestao'])
        Cron = type(self.env['ir.cron'])
        auto = self.env.ref('gz_conciliacao.gzc_cron_aplicar_automaticas')

        def rodar():
            with patch.object(Sugestao, '_gzc_sugerir_lote', autospec=True,
                              return_value=(0, 0, [])), \
                    patch.object(Cron, '_commit_progress', autospec=True, return_value=60.0), \
                    patch.object(Cron, '_trigger', autospec=True) as disparo:
                self.env['gzc.sugestao'].sudo()._cron_gzc_sugerir_pendentes()
            return [c.args[0] for c in disparo.call_args_list]

        self.assertEqual(rodar(), [])                       # nothing eligible
        self._linhas(('A', -20.0, 'TARIFA PACOTE SERVICOS'))
        self.assertEqual(rodar(), [auto])
