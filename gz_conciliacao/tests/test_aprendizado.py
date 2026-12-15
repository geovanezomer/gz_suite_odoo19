# -*- coding: utf-8 -*-
"""Learning service (T8, decisao_admin §3.8): D-3, D-4, D-5 and the learning rules.

Moves are reconciled the core way (``common_gzc.conciliar_linha`` style:
one ``write`` with ``skip_readonly_check`` on the statement move), never
through the applier (T6), so these tests only depend on the learning service.
"""
import json
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import aprendizado

from .common_gzc import SIGLAS, GzcCommon

TEXTO_POSTO = 'COMPRA POSTO SAO JOSE CRICIUMA'


@tagged('post_install', '-at_install')
class TestAprendizado(GzcCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Padrao = cls.env['gzc.padrao']
        cls.Evento = cls.env['gzc.padrao.evento']
        cls.cliente = cls.env['res.partner'].create({'name': 'Orthophysio Medicos'})
        cls.despesa2 = {s: cls.copy_account(cls.dados[s]['default_account_expense'])
                        for s in ('A', 'B')}

    # ------------------------------------------------------------- helpers
    def _lancar(self, linha, partes):
        """Turn the suspense line into counterparts ``[(conta, balance, partner)]``."""
        linha = linha.sudo()
        _liq, suspensa, _outras = linha._seek_for_lines()
        comandos = []
        for i, (conta, balance, parceiro) in enumerate(partes):
            vals = {'account_id': conta.id, 'balance': balance,
                    'partner_id': parceiro.id if parceiro else False}
            if i == 0:
                comandos.append(Command.update(suspensa.id, vals))
            else:
                comandos.append(Command.create({**vals, 'name': 'split %s' % i}))
        linha.move_id.with_context(skip_readonly_check=True).write({'line_ids': comandos})
        self.assertTrue(linha.is_reconciled)
        return linha

    def _classificar(self, sigla='A', valor=-150.0, texto=TEXTO_POSTO, conta=None, data='2026-09-10',
                     **vals):
        linha = self.criar_linha(sigla, valor=valor, texto=texto, data=data, **vals)
        conta = conta or self.dados[sigla]['default_account_expense']
        return self._lancar(linha, [(conta, -valor, None)])

    def _titulo(self, sigla='A', valor=1000.0, parceiro=None):
        dados = self.dados[sigla]
        move = self.env['account.move'].with_company(dados['company']).create({
            'move_type': 'entry', 'date': '2026-09-01', 'journal_id': dados['default_journal_misc'].id,
            'line_ids': [
                Command.create({'account_id': dados['default_account_receivable'].id,
                                'partner_id': (parceiro or self.cliente).id, 'balance': valor,
                                'name': 'NF 123'}),
                Command.create({'account_id': dados['default_account_revenue'].id,
                                'balance': -valor, 'name': 'NF 123'}),
            ],
        })
        move.action_post()
        return move.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')

    def _casar(self, linha, titulo, diferenca=None):
        """Match ``linha`` with ``titulo`` (optionally writing off ``(conta, balance)``)."""
        partes = [(titulo.account_id, -titulo.amount_residual, titulo.partner_id)]
        if diferenca:
            partes.append((diferenca[0], diferenca[1], None))
        self._lancar(linha, partes)
        contrapartida = linha.move_id.line_ids.filtered(lambda l: l.account_id == titulo.account_id)
        (contrapartida | titulo).reconcile()
        self.assertTrue(titulo.reconciled)
        return linha

    def _decisao(self, linha, acao='lancar', resultado='aceitou', canal='ui', sugestao=None,
                 env=None):
        env = env or self.env
        # Decisions are written by the audit service as superuser (audit A-2).
        return env['gzc.decisao'].sudo().create({
            'statement_line_id': linha.id, 'acao': acao, 'resultado': resultado,
            'canal': canal, 'sugestao_json': sugestao or {}, 'valor': abs(linha.amount),
        }).with_env(env)

    def _padroes(self, sigla='A', **dominio):
        dom = [('company_id', '=', self.empresas[sigla].id)]
        dom += [(k, '=', v) for k, v in dominio.items()]
        return self.Padrao.with_context(active_test=False).search(dom)

    # ------------------------------------------------------------------ D-3
    def test_d3_reconstruir_duas_vezes_nao_infla(self):
        self._classificar()
        aprendizado.reconstruir(self.env, self.empresas['A'])
        padrao = self._padroes(tipo='classificacao')
        self.assertEqual(len(padrao), 1)
        self.assertEqual(padrao.n_pos, 1)
        # The old weekly cron counted each line again on every run: three runs
        # would have reached the "trusted at 3" threshold with one confirmation.
        for _i in range(3):
            resumo = aprendizado.reconstruir(self.env, self.empresas['A'])
            self.assertEqual(resumo['eventos_novos'], 0)
        padrao.invalidate_recordset()
        self.assertEqual(padrao.n_pos, 1)
        self.assertEqual(self.Evento.search_count([('padrao_id', '=', padrao.id)]), 1)
        self.assertEqual(padrao.chave, 'POSTO SAO JOSE CRICIUMA')
        valor = json.loads(self.env['ir.config_parameter'].sudo().get_param(
            'gz_conciliacao.reconstruido.%d' % self.empresas['A'].id))
        self.assertEqual(valor['total'], 1)

    def test_d3_decisao_e_reconstrucao_contam_uma_vez(self):
        linha = self._classificar()
        aprendizado.registrar(self.env, self._decisao(linha), 'aplicou')
        aprendizado.registrar(self.env, self._decisao(linha, resultado='manual'), 'aplicou')
        aprendizado.reconstruir(self.env, self.empresas['A'])
        padrao = self._padroes(tipo='classificacao')
        self.assertEqual(padrao.n_pos, 1)
        self.assertEqual(padrao.evento_ids.origem, 'decisao')

    def test_tres_linhas_distintas_chegam_a_tres(self):
        for dia, valor in (('2026-09-01', -100.0), ('2026-09-05', -150.0), ('2026-09-09', -400.0)):
            linha = self._classificar(valor=valor, data=dia)
            aprendizado.registrar(self.env, self._decisao(linha), 'aplicou')
        padrao = self._padroes(tipo='classificacao')
        self.assertEqual((padrao.n_pos, padrao.n_neg, padrao.predominancia), (3, 0, 1.0))
        self.assertEqual(padrao.mediana_valor, 150.0)
        info, = aprendizado.consultar(self.env, self.empresas['A'])
        self.assertEqual((info.id, info.n_pos, info.mediana_valor), (padrao.id, 3, 15000))
        self.assertEqual(info.destino_account_id, self.dados['A']['default_account_expense'].id)
        self.assertEqual(str(info.ultima_vez), '2026-09-09')

    # ------------------------------------------------------------------ D-4
    def test_d4_linha_sem_parceiro_em_b_com_usuario_em_a(self):
        operador = self.criar_usuario('gzc_t8_op_ab', 'gz_conciliacao.group_gzc_operador',
                                      siglas=('A', 'B'))
        env_op = self.env(user=operador, context={'allowed_company_ids': [self.empresas['A'].id]})
        self.assertEqual(env_op.company, self.empresas['A'])
        linha = self._classificar('B')
        self.assertFalse(linha.partner_id)
        decisao = self._decisao(linha)
        resultado = aprendizado.registrar(env_op, decisao, 'aplicou')
        self.assertEqual(resultado['positivos'], 1)
        self.assertFalse(self._padroes('A'))
        padrao = self._padroes('B', tipo='classificacao')
        self.assertEqual(len(padrao), 1)
        self.assertEqual(padrao.company_id, self.empresas['B'])
        self.assertEqual(padrao.evento_ids.company_id, self.empresas['B'])
        self.assertEqual(padrao.destino_account_id, self.dados['B']['default_account_expense'])

    def test_operador_escreve_so_pelo_servico(self):
        operador = self.criar_usuario('gzc_t8_op', 'gz_conciliacao.group_gzc_operador')
        env_op = self.env(user=operador)
        linha = self._classificar()
        decisao = self._decisao(linha, env=env_op)
        aprendizado.registrar(env_op, decisao, 'aplicou')
        padrao = self._padroes(tipo='classificacao')
        self.assertEqual(padrao.n_pos, 1)
        # Reading is allowed, writing through the ORM is not (V8 item 8).
        self.assertEqual(env_op['gzc.padrao'].search([]), padrao)
        with self.assertRaises(AccessError):
            env_op['gzc.padrao'].create({
                'sentido': 'saida', 'tipo': 'classificacao', 'tipo_chave': 'texto',
                'chave': 'OUTRA CHAVE', 'company_id': self.empresas['A'].id,
            })
        with self.assertRaises(AccessError):
            padrao.with_user(operador).write({'n_pos': 9})
        with self.assertRaises(AccessError):
            env_op['gzc.padrao.evento'].create({
                'padrao_id': padrao.id, 'statement_line_id': linha.id, 'tipo': 'negativo'})

    # ------------------------------------------------------------------ D-5
    def test_d5_casar_titulo_nao_ensina_receber_pagar(self):
        titulo = self._titulo()
        linha = self.criar_linha('A', valor=1000.0, texto='PIX RECEBIDO ORTHOPHYSIO MEDICOS')
        self._casar(linha, titulo)
        aprendizado.registrar(self.env, self._decisao(linha, acao='casar'), 'aplicou')
        aprendizado.reconstruir(self.env, self.empresas['A'])
        self.assertFalse(self._padroes(tipo='classificacao'))
        self.assertFalse(self.Padrao.search([
            ('destino_account_id.account_type', 'in', ('asset_receivable', 'liability_payable'))]))
        parceiro = self._padroes(tipo='parceiro')
        self.assertEqual(len(parceiro), 1)
        self.assertEqual(parceiro.destino_partner_id, self.cliente)
        self.assertEqual((parceiro.tipo_chave, parceiro.chave), ('texto', 'ORTHOPHYSIO MEDICOS'))
        self.assertEqual(parceiro.n_pos, 1)

    def test_d5_casar_com_baixa_nao_ensina_conta_da_baixa(self):
        titulo = self._titulo()
        desconto = self.dados['A']['default_account_expense']
        linha = self.criar_linha('A', valor=990.0, texto='PIX RECEBIDO ORTHOPHYSIO MEDICOS')
        self._casar(linha, titulo, diferenca=(desconto, 10.0))
        aprendizado.registrar(self.env, self._decisao(linha, acao='casar'), 'aplicou')
        self.assertFalse(self._padroes(tipo='classificacao'))
        self.assertEqual(len(self._padroes(tipo='parceiro')), 1)

    # ------------------------------------------------------- negative learning
    def test_ajuste_gera_negativo_no_padrao_sugerido(self):
        linha1 = self._classificar(data='2026-09-01')
        aprendizado.registrar(self.env, self._decisao(linha1), 'aplicou')
        sugerido = self._padroes(tipo='classificacao')
        linha2 = self._classificar(data='2026-09-02', conta=self.despesa2['A'])
        decisao = self._decisao(linha2, resultado='ajustou', sugestao={'padrao_id': sugerido.id})
        resultado = aprendizado.registrar(self.env, decisao, 'aplicou')
        self.assertEqual((resultado['positivos'], resultado['negativos']), (1, 1))
        self.assertEqual((sugerido.n_pos, sugerido.n_neg), (1, 1))
        self.assertTrue(sugerido.ultimo_negativo_em)
        self.assertEqual(sugerido.predominancia, 0.5)
        novo = self._padroes(tipo='classificacao', destino_account_id=self.despesa2['A'].id)
        self.assertEqual((novo.n_pos, novo.predominancia), (1, 0.5))

    def test_desfazer_remove_positivo_e_grava_negativo(self):
        linha = self._classificar()
        original = self._decisao(linha)
        aprendizado.registrar(self.env, original, 'aplicou')
        padrao = self._padroes(tipo='classificacao')
        self.assertEqual(padrao.n_pos, 1)
        linha.sudo().action_undo_reconciliation()
        self.assertFalse(linha.is_reconciled)
        desfeita = self._decisao(linha, resultado='desfeita')
        resultado = aprendizado.registrar(self.env, desfeita, 'desfez')
        self.assertEqual(resultado['negativos'], 1)
        self.assertEqual((padrao.n_pos, padrao.n_neg), (0, 1))
        self.assertFalse(padrao.evento_ids.filtered(lambda e: e.tipo == 'positivo'))
        # Rebuilding does not bring the undone line back.
        aprendizado.reconstruir(self.env, self.empresas['A'])
        self.assertEqual(padrao.n_pos, 0)

    def test_reconstruir_remove_historico_de_linha_desfeita(self):
        linha = self._classificar()
        aprendizado.reconstruir(self.env, self.empresas['A'])
        padrao = self._padroes(tipo='classificacao')
        self.assertEqual(padrao.n_pos, 1)
        linha.sudo().action_undo_reconciliation()
        resumo = aprendizado.reconstruir(self.env, self.empresas['A'])
        self.assertEqual(resumo['eventos_removidos'], 1)
        self.assertEqual(padrao.n_pos, 0)

    def test_esquecer_revoga_e_grava_negativo(self):
        linha = self._classificar()
        aprendizado.registrar(self.env, self._decisao(linha), 'aplicou')
        padrao = self._padroes(tipo='classificacao')
        self.assertEqual(aprendizado.esquecer(self.env, padrao, 'k1'), {'ok': True, 'repetida': False})
        self.assertEqual((padrao.estado, padrao.n_neg), ('revogado', 1))
        self.assertEqual(aprendizado.esquecer(self.env, padrao, 'k1'), {'ok': True, 'repetida': True})
        self.assertEqual(padrao.n_neg, 1)
        self.assertEqual(aprendizado.consultar(self.env, self.empresas['A']), [])
        # New confirmations do not resurrect a forgotten pattern.
        outra = self._classificar(data='2026-09-12')
        aprendizado.registrar(self.env, self._decisao(outra), 'aplicou')
        self.assertEqual((padrao.estado, padrao.n_pos), ('revogado', 2))

    # ------------------------------------------------------------- what is learned
    def test_chave_generica_nao_aprende(self):
        linha = self._classificar(texto='PIX ENVIADO')
        self.assertIsNone(aprendizado._chave_sem_parceiro(linha))
        resultado = aprendizado.registrar(self.env, self._decisao(linha), 'aplicou')
        aprendizado.reconstruir(self.env, self.empresas['A'])
        self.assertEqual(resultado['positivos'], 0)
        self.assertFalse(self._padroes())

    def test_rateio_aprende_so_a_maior(self):
        linha = self.criar_linha('A', valor=-1000.0, texto=TEXTO_POSTO)
        self._lancar(linha, [(self.despesa2['A'], 300.0, None),
                             (self.dados['A']['default_account_expense'], 700.0, None)])
        aprendizado.registrar(self.env, self._decisao(linha), 'aplicou')
        padrao = self._padroes(tipo='classificacao')
        self.assertEqual(len(padrao), 1)
        self.assertEqual(padrao.destino_account_id, self.dados['A']['default_account_expense'])

    def test_documento_tem_prioridade_e_cnpj_proprio_e_ignorado(self):
        self.empresas['A'].vat = '11.222.333/0001-81'
        linha = self._classificar(texto='PIX ENVIADO 11.222.333/0001-81 45.723.174/0001-10 FULANO')
        aprendizado.registrar(self.env, self._decisao(linha), 'aplicou')
        padrao = self._padroes(tipo='classificacao')
        self.assertEqual((padrao.tipo_chave, padrao.chave), ('documento', '45723174000110'))

    def test_parceiro_na_linha_aprende_texto_e_parceiro(self):
        fornecedor = self.env['res.partner'].create({'name': 'Posto Sao Jose'})
        linha = self._classificar(partner_id=fornecedor.id)
        aprendizado.registrar(self.env, self._decisao(linha), 'aplicou')
        chaves = set(self._padroes(tipo='classificacao').mapped(lambda p: (p.tipo_chave, p.chave)))
        self.assertEqual(chaves, {('texto', 'POSTO SAO JOSE CRICIUMA'),
                                  ('parceiro', 'partner:%d' % fornecedor.id)})

    def test_transferencia_nao_ensina(self):
        conta = self.empresas['A'].transfer_account_id
        self.assertTrue(conta)
        self._classificar(conta=conta)
        aprendizado.reconstruir(self.env, self.empresas['A'])
        self.assertFalse(self._padroes())

    def test_canal_legado_nao_registra(self):
        linha = self._classificar()
        resultado = aprendizado.registrar(self.env, self._decisao(linha, canal='legado'), 'aplicou')
        self.assertEqual(resultado['positivos'], 0)
        self.assertFalse(self._padroes())

    # ---------------------------------------------------------- multi-company
    def test_isolamento_cinco_empresas(self):
        for sigla in SIGLAS:
            self._classificar(sigla)
        aprendizado.reconstruir(self.env, self.empresas['A'])
        self.assertEqual(self.Padrao.search([]).company_id, self.empresas['A'])
        for sigla in SIGLAS[1:]:
            aprendizado.reconstruir(self.env, self.empresas[sigla])
        for sigla in SIGLAS:
            padrao = self._padroes(sigla)
            self.assertEqual(len(padrao), 1)
            self.assertEqual((padrao.n_pos, padrao.predominancia), (1, 1.0))
            self.assertEqual(padrao.destino_account_id, self.dados[sigla]['default_account_expense'])
            self.assertEqual(padrao.evento_ids.statement_line_id.company_id, self.empresas[sigla])
            infos = aprendizado.consultar(
                self.env(context={'allowed_company_ids': [self.empresas[sigla].id]}),
                self.empresas[sigla])
            self.assertEqual([i.id for i in infos], padrao.ids)

    def test_cron_reconstroi_empresas_pendentes(self):
        self._classificar('C')
        ICP = self.env['ir.config_parameter'].sudo()
        cron = self.env.ref('gz_conciliacao.ir_cron_gzc_reconstruir_aprendizado')
        self.assertEqual(cron.model_id.model, 'gzc.padrao')
        with patch.object(type(self.env['ir.cron']), '_commit_progress',
                          lambda self_, processed=0, **kw: float('inf')):
            self.env['gzc.padrao']._cron_gzc_reconstruir_aprendizado()
            for company in self.todas_empresas:
                self.assertTrue(ICP.get_param('gz_conciliacao.reconstruido.%d' % company.id))
            self.assertEqual(self._padroes('C').n_pos, 1)
            # Nothing pending now; queueing one company rebuilds only it.
            self.assertFalse(aprendizado.empresas_pendentes(self.env) & self.todas_empresas)
            aprendizado.agendar_reconstrucao(self.env, self.empresas['C'])
            self.assertEqual(aprendizado.empresas_pendentes(self.env) & self.todas_empresas,
                             self.empresas['C'])
            self.env['gzc.padrao']._cron_gzc_reconstruir_aprendizado()
            self.assertFalse(ICP.get_param('gz_conciliacao.reconstruir_pendentes'))
        self.assertEqual(self._padroes('C').n_pos, 1)
