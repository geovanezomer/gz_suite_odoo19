# -*- coding: utf-8 -*-
"""Final audit, round 1 (7.5/10) — permanent tests of the findings A-1, A-2, M-1, M-2, B-4.

Each class reproduces one attack of the auditor's exploratory probe (``gzc_sonda``) and
asserts the decision of the administrator (validacoes_admin V24–V28):

* A-1 (V25): an Operator only READS ``gzc.sugestao``; the batch and the automatic job
  recalculate the line's suggestion right before applying and apply only when the recalculated
  one still meets the criterion; a click-less channel never applies without a fingerprint; the
  fingerprint covers action, band, display level, rule and target.
* A-2 (V25): ``gzc.decisao``/``gzc.lote`` are read-only for Operator and Manager; the audit
  service writes them with the real user and a validated channel.
* M-1 (V26): ``classificar_lote`` applies the engine's anti-duplicate guard.
* M-2 (V24): Ready/automatic rules need a Manager in create/write/unlink (ORM, not only the
  API); a generic rule by a non-Manager is refused by the model; the ready-made BR rules are
  exempt only through the internal (non-forgeable) context.
* B-4 (V28): the public ``aplicar`` does not take any channel label from the caller.

Round 2 (9.0/10, validacoes_admin V29–V32), class :class:`TestRodada2`:

* N-1 (V29): a regex of a non-Manager is judged by its behaviour; a partner-mapping rule of a
  non-Manager never leads to green until a Manager approves it (``gzc_aprovada_por_id``).
* N-2 (V30): ``gzc.importacao`` is read-only for the Operator; the import service writes it.
* B-7 (V31): the generic-rule check only runs when a text condition changes.

The concurrency findings B-2/B-3 (V27) and B-8 (V32, no ERROR line in the race of the batch
key) are in ``test_aplicador_concorrencia.py`` (two real cursors, tag ``gzc_concorrencia``);
B-1 is the fix of ``test_i18n.py`` itself.
"""
import base64
import uuid

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import aplicador, apresentacao, auditoria, automaticas
from odoo.addons.gz_conciliacao.services import regras as svc_regras
from odoo.addons.gz_conciliacao.services import sugestoes

from .test_api import ApiCommon
from .test_importador import gerar_ofx


def k():
    return str(uuid.uuid4())


class AuditoriaCommon(ApiCommon):

    def confira(self, valor=512.0):
        """Receivable of the partner without the CNPJ in the text → Check (not Ready)."""
        titulo = self.titulo(valor, parceiro=self.cliente, vencimento='2026-09-10')
        linha = self.criar_linha('A', valor=valor, data='2026-09-10',
                                 texto='PIX RECEBIDO ZETA ORTODONTIA')
        sugestoes.recalcular(self.env, linhas=linha)
        self.assertNotEqual(linha.gzc_sugestao_id.exibicao, 'pronto')
        return linha, titulo

    def regra(self, env=None, **vals):
        env = env or self.env
        base = {'name': 'Rent', 'company_id': self.empresas['A'].id, 'match_label': 'contains',
                'match_label_param': 'ALUGUEL MATRIZ', 'gzc_sentido': 'saida',
                'line_ids': [Command.create({'account_id': self.despesa.id,
                                             'amount_type': 'percentage',
                                             'amount_string': '100'})]}
        base.update(vals)
        return env['account.reconcile.model'].with_company(self.empresas['A']).create(base)


# =============================================================================
# A-1 — forged suggestions
# =============================================================================
@tagged('post_install', '-at_install', 'gzc_auditoria')
class TestA1SugestaoForjada(AuditoriaCommon):

    def test_operador_so_le_sugestao(self):
        """Probe 03a/03b: the Operator wrote ``exibicao``/``regra_id``/``dados`` by RPC."""
        linha, _t = self.confira()
        sug = linha.gzc_sugestao_id.with_user(self.operador).with_context(
            allowed_company_ids=self.empresas['A'].ids)
        self.assertTrue(sug.read(['exibicao']))
        with self.assertRaises(AccessError):
            sug.write({'exibicao': 'pronto', 'faixa_motor': 'verde', 'pronto': True})
        with self.assertRaises(AccessError):
            sug.unlink()
        outra = self.criar_linha('A', valor=-5.0, texto='QUALQUER')
        with self.assertRaises(AccessError):
            self.env(user=self.operador)['gzc.sugestao'].with_context(
                allowed_company_ids=self.empresas['A'].ids).create(
                {'statement_line_id': outra.id, 'exibicao': 'pronto'})

    def test_operador_continua_sugerindo_e_conciliando(self):
        """The services write the suggestion for the Operator (queue, apply, reservation)."""
        linha, titulo = self.pronta(valor=333.0)
        linha.gzc_sugestao_id.sudo().unlink()
        api = self.api(self.operador)
        api.fila({})
        sug = linha.gzc_sugestao_id
        self.assertEqual(sug.exibicao, 'pronto')
        res = api.aplicar(linha.id, apresentacao.decisao_da_sugestao(sug), k())
        self.assertTrue(res['ok'])
        self.assertTrue(linha.is_reconciled)
        self.assertFalse(linha.gzc_sugestao_id, "the applied line's suggestion is released")
        self.assertEqual(self.env['gzc.decisao'].browse(res['decisao_id']).user_id, self.operador)

    def test_lote_recalcula_e_recusa_exibicao_forjada(self):
        """Probe 03a: a Check suggestion turned into Ready is never confirmed in batch."""
        linha, titulo = self.confira()
        # Even if the stored row is changed (sudo here: the ACL already refuses the Operator),
        # the batch recalculates the line and finds the real display level.
        linha.gzc_sugestao_id.sudo().write({'exibicao': 'pronto', 'faixa_motor': 'verde',
                                            'pronto': True})
        res = self.api(self.operador).aplicar_lote([linha.id], k())
        self.assertNotIn(linha.id, res['feitas'])
        self.assertEqual([p['id'] for p in res['puladas']], [linha.id])
        self.assertFalse(linha.is_reconciled)
        self.assertFalse(titulo.reconciled)
        self.assertFalse(self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)]))

    def test_lote_aplica_pronto_recalculado(self):
        linha, titulo = self.pronta(valor=401.0)
        res = self.api(self.operador).aplicar_lote([linha.id], k())
        self.assertEqual(res['feitas'], [linha.id])
        decisao = self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)])
        self.assertEqual((decisao.canal, decisao.exibicao, decisao.resultado),
                         ('lote', 'pronto', 'aceitou'))

    def test_automaticas_recalcula_e_recusa_sugestao_forjada(self):
        """Probe 03b: forged automatic rule + green + empty fingerprint + arbitrary account."""
        regra_auto = self.regra(name='Fee auto', trigger='auto_reconcile', sequence=1,
                                match_label_param='TARIFAXYZ')
        conta = self.dados['A']['default_account_revenue']
        linha = self.criar_linha('A', valor=-333.0, texto='PIX ENVIADO JOAO DA SILVA')
        sugestoes.recalcular(self.env, linhas=linha)
        linha.gzc_sugestao_id.sudo().write({
            'acao': 'lancar', 'faixa_motor': 'verde', 'exibicao': 'pronto', 'pronto': True,
            'regra_id': regra_auto.id, 'impressao': False,
            'dados': {'alvo': {'rateio': [{'account_id': conta.id, 'valor': -33300}]}}})
        res = automaticas.aplicar_automaticas(self.env(su=True), self.empresas['A'])
        self.assertNotIn(linha.id, res['feitas'])
        self.assertFalse(linha.is_reconciled)
        self.assertFalse(self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)]))

    def test_aplicador_recusa_canal_sem_clique_sem_impressao(self):
        """Batch/automatic never apply without the fingerprint of the current suggestion."""
        linha, titulo = self.pronta(valor=275.0)
        sug = linha.gzc_sugestao_id
        decisao = dict(apresentacao.decisao_da_sugestao(sug), sugestao_impressao='')
        for canal in ('lote', 'auto'):
            with self.subTest(canal=canal), self.assertRaises(UserError):
                aplicador.aplicar(self.env, linha, decisao, k(), canal=canal, sugestao=sug)
        sug.sudo().impressao = False
        with self.assertRaises(UserError):
            aplicador.aplicar(self.env, linha, decisao, k(), canal='lote', sugestao=sug)
        self.assertFalse(linha.is_reconciled)

    def test_impressao_cobre_acao_faixa_exibicao_regra_e_alvo(self):
        linha, titulo = self.pronta(valor=290.0)
        outro = self.titulo(290.0, parceiro=self.cliente, vencimento='2026-09-11')
        regra = self.regra()
        sug = linha.gzc_sugestao_id
        self.assertEqual(sugestoes.impressao_vigente(self.env, sug), sug.impressao)
        dados = dict(sug.dados)
        dados['alvo'] = dict(dados['alvo'], aml_ids=outro.ids)
        originais = {'exibicao': sug.exibicao, 'faixa_motor': sug.faixa_motor, 'acao': sug.acao,
                     'regra_id': sug.regra_id.id, 'dados': dict(sug.dados)}
        for vals in ({'exibicao': 'confira'}, {'faixa_motor': 'azul'}, {'acao': 'lancar'},
                     {'regra_id': regra.id}, {'dados': dados}):
            with self.subTest(vals=list(vals)):
                sug.sudo().write(vals)
                self.assertNotEqual(sugestoes.impressao_vigente(self.env, sug), sug.impressao)
                sug.sudo().write(originais)
                self.assertEqual(sugestoes.impressao_vigente(self.env, sug), sug.impressao)


# =============================================================================
# A-2 — forged audit trail
# =============================================================================
@tagged('post_install', '-at_install', 'gzc_auditoria')
class TestA2TrilhaForjada(AuditoriaCommon):

    def _vals(self, linha, **extra):
        return dict({'statement_line_id': linha.id, 'acao': 'casar', 'canal': 'auto',
                     'resultado': 'aceitou', 'faixa': 'verde', 'exibicao': 'pronto',
                     'user_id': self.gestor.id, 'chave': k(), 'valor': 55.0}, **extra)

    def test_operador_e_gestor_nao_criam_decisao(self):
        """Probe 10: forged decision ``canal=auto``, ``user=gestor`` on an open line."""
        linha = self.criar_linha('A', valor=55.0, texto='PIX RECEBIDO FORJA')
        for usuario in (self.operador, self.gestor):
            with self.subTest(usuario=usuario.login), self.assertRaises(AccessError):
                self.env(user=usuario)['gzc.decisao'].with_context(
                    allowed_company_ids=self.empresas['A'].ids).create(self._vals(linha))
        self.assertFalse(self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)]))

    def test_disjuntor_nao_desarma_por_forja(self):
        """Probe 11: 400 forged 'accepted' decisions switched the circuit breaker off."""
        A = self.empresas['A'].sudo()
        A.write({'gzc_disjuntor_min': 5, 'gzc_precisao_min': 98.0})
        linha = self.criar_linha('A', valor=56.0, texto='PIX RECEBIDO DISJ')
        self.env['gzc.decisao'].sudo().create([
            {'statement_line_id': linha.id, 'acao': 'casar', 'canal': 'ui',
             'resultado': 'ajustou', 'faixa': 'verde', 'chave': k()} for _i in range(5)])
        self.assertTrue(auditoria.disjuntor_ativo(A))
        Dec = self.env(user=self.operador)['gzc.decisao'].with_context(
            allowed_company_ids=self.empresas['A'].ids)
        with self.assertRaises(AccessError):
            Dec.create([{'statement_line_id': linha.id, 'acao': 'casar', 'canal': 'ui',
                         'resultado': 'aceitou', 'faixa': 'verde', 'chave': k()}
                        for _i in range(40)])
        self.assertTrue(auditoria.disjuntor_ativo(A))

    def test_gestor_nao_edita_revisao_direto(self):
        linha = self.criar_linha('A', valor=-30.0, texto='TARIFA')
        res = self.api(self.operador).aplicar(linha.id, {'acao': 'lancar', 'rateio': [
            {'account_id': self.despesa.id, 'valor': 30.0}]}, k())
        decisao = self.env['gzc.decisao'].browse(res['decisao_id'])
        decisao.sudo().write({'revisar': True})
        with self.assertRaises(AccessError):
            decisao.with_user(self.gestor).write({'revisado_por_id': self.operador.id})
        # The review goes through the API, which records the real Manager.
        self.api(self.gestor).marcar_revisado([decisao.id])
        self.assertEqual(decisao.revisado_por_id, self.gestor)
        self.assertTrue(decisao.revisado_em)

    def test_operador_nao_cria_lote(self):
        with self.assertRaises(AccessError):
            self.env(user=self.operador)['gzc.lote'].with_context(
                allowed_company_ids=self.empresas['A'].ids).create(
                {'company_id': self.empresas['A'].id, 'chave': 'X', 'tipo': 'auto'})

    def test_servico_forca_usuario_real_e_canal_valido(self):
        linha = self.criar_linha('A', valor=57.0, texto='PIX RECEBIDO SERVICO')
        env_op = self.env(user=self.operador, context=dict(
            self.env.context, allowed_company_ids=self.empresas['A'].ids))
        vals = self._vals(linha, canal='ui')
        decisao = auditoria.registrar_decisao(env_op, **vals)
        self.assertEqual(decisao.user_id, self.operador, "user_id comes from the session")
        for canal, erro in (('legado', UserError), ('livre', UserError), ('auto', AccessError)):
            with self.subTest(canal=canal), self.assertRaises(erro):
                auditoria.registrar_decisao(env_op, **self._vals(linha, canal=canal))
        lote, _existia = auditoria.obter_lote(env_op, self.empresas['A'], k(), 'confirmar')
        self.assertEqual(lote.user_id, self.operador)


# =============================================================================
# M-1 — classify in batch over an open bill
# =============================================================================
@tagged('post_install', '-at_install', 'gzc_auditoria')
class TestM1ClassificarGuarda(AuditoriaCommon):

    def setUp(self):
        super().setUp()
        self.regra(name='Rent', match_label_param='ALUGUEL',
                   line_ids=[Command.create({'account_id': self.despesa.id,
                                             'partner_id': self.cliente.id,
                                             'amount_type': 'percentage',
                                             'amount_string': '100'})])

    def test_titulo_aberto_do_parceiro_recusa(self):
        """Probe 06: rule with partner + bill of 1,500 of the partner + line −1,500."""
        titulo = self.titulo(1500.0, tipo='pagar', parceiro=self.cliente, vencimento='2026-09-10')
        linha = self.criar_linha('A', valor=-1500.0, data='2026-09-10', texto='PAGTO ALUGUEL SET')
        sugestoes.recalcular(self.env, linhas=linha)
        res = self.api(self.operador).classificar_lote(
            [linha.id], [{'account_id': self.despesa.id}], k())
        self.assertNotIn(linha.id, res['feitas'])
        self.assertEqual([p['id'] for p in res['puladas']], [linha.id])
        self.assertTrue(res['puladas'][0]['motivo'])
        self.assertFalse(linha.is_reconciled)
        self.assertFalse(titulo.reconciled)

    def test_sugestao_velha_e_recalculada_antes_da_triagem(self):
        """The suggestion was computed before the bill existed: it is recalculated."""
        linha = self.criar_linha('A', valor=-1700.0, data='2026-09-10', texto='PAGTO ALUGUEL OUT')
        sugestoes.recalcular(self.env, linhas=linha)
        self.assertEqual(linha.gzc_sugestao_id.acao, 'lancar')
        self.titulo(1700.0, tipo='pagar', parceiro=self.cliente, vencimento='2026-09-10')
        res = self.api(self.operador).classificar_lote(
            [linha.id], [{'account_id': self.despesa.id}], k())
        self.assertNotIn(linha.id, res['feitas'])
        self.assertFalse(linha.is_reconciled)

    def test_parceiro_do_rateio_com_titulo_igual_recusa(self):
        titulo = self.titulo(321.0, tipo='pagar', parceiro=self.partner_b, vencimento='2026-07-01')
        linha = self.criar_linha('A', valor=-321.0, data='2026-09-10', texto='DEBITO AUTOMATICO 77')
        res = self.api(self.operador).classificar_lote(
            [linha.id], [{'account_id': self.despesa.id, 'partner_id': self.partner_b.id}], k())
        self.assertNotIn(linha.id, res['feitas'])
        self.assertFalse(titulo.reconciled)

    def test_sem_titulo_continua_classificando(self):
        linha = self.criar_linha('A', valor=-44.0, data='2026-09-10', texto='PAGTO ALUGUEL GARAGEM')
        res = self.api(self.operador).classificar_lote(
            [linha.id], [{'account_id': self.despesa.id}], k())
        self.assertEqual(res['feitas'], [linha.id])
        self.assertTrue(linha.is_reconciled)


# =============================================================================
# M-2 — rules by the ORM
# =============================================================================
@tagged('post_install', '-at_install', 'gzc_auditoria')
class TestM2RegrasPeloOrm(AuditoriaCommon):

    def env_op(self, **contexto):
        return self.env(user=self.operador, context=dict(
            self.env.context, allowed_company_ids=self.empresas['A'].ids, **contexto))

    def test_operador_nao_cria_regra_pronto(self):
        """Probe 05b: 'contains ENVIADO', outcome Ready, created by an Operator by RPC."""
        with self.assertRaises(AccessError):
            self.regra(self.env_op(), name='Any PIX', match_label_param='ENVIADO',
                       gzc_destino='pronto')
        with self.assertRaises(AccessError):
            self.regra(self.env_op(), name='Parking', match_label_param='ESTACIONAMENTO CENTRAL',
                       gzc_destino='pronto')

    def test_operador_nao_promove_nem_apaga_regra_pronta_ou_automatica(self):
        sugerir = self.regra(self.env_op(), name='Parking', match_label_param='ESTACIONAMENTO')
        with self.assertRaises(AccessError):
            sugerir.write({'gzc_destino': 'pronto'})
        pronta = self.regra(name='Ready', match_label_param='CONDOMINIO', gzc_destino='pronto')
        automatica = self.regra(name='Auto', match_label_param='TARIFA PACOTE',
                                trigger='auto_reconcile')
        for regra in (pronta, automatica):
            with self.subTest(regra=regra.name):
                with self.assertRaises(AccessError):
                    regra.with_env(self.env_op()).unlink()
                with self.assertRaises(AccessError):
                    regra.with_env(self.env_op()).write({'name': 'renamed'})
                self.assertTrue(regra.exists())
        sugerir.unlink()   # a Suggest rule stays the Operator's

    def test_operador_nao_cria_regra_generica(self):
        for vals in ({'match_label_param': 'PIX ENVIADO'}, {'match_label': False},
                     {'match_label': 'not_contains', 'match_label_param': 'XYZ'}):
            with self.subTest(vals=vals), self.assertRaises(ValidationError):
                self.regra(self.env_op(), name='Generic', match_amount='lower',
                           match_amount_max=50.0, **vals)
        especifica = self.regra(self.env_op(), name='Specific', match_label_param='CENTRAL PARKING')
        with self.assertRaises(ValidationError):
            especifica.write({'match_label_param': 'PIX ENVIADO'})

    def test_contexto_forjado_nao_isenta(self):
        for chave in ('gzc_regra_interna', 'gzc_interno', 'gzc_contexto_interno',
                      'gzc_regras_br', 'install_mode'):
            with self.subTest(chave=chave), self.assertRaises(ValidationError):
                self.regra(self.env_op(**{chave: True}), name='Generic',
                           match_label_param='PIX ENVIADO')

    def test_gestor_cria_pronta_e_generica(self):
        regra = self.regra(name='Generic Ready', match_label_param='PIX ENVIADO',
                           gzc_destino='pronto')
        self.assertTrue(regra.exists())

    def test_regras_prontas_br_pelo_operador(self):
        resultado = svc_regras.ativar_regras_br(self.env_op(), self.empresas['A'].with_env(
            self.env_op()))
        criadas = self.env['account.reconcile.model'].search(
            [('company_id', '=', self.empresas['A'].id), ('gzc_chave', '=like', 'regra_br:%')])
        self.assertEqual(len(criadas), len(resultado['criadas']))

    def test_api_regra_salvar_pronto_exige_gestor(self):
        linha = self.criar_linha('A', valor=-80.0, texto='CONDOMINIO EDIFICIO SOL 09')
        vals = {'linha_id': linha.id, 'nome': 'Condo',
                'condicoes': {'texto': 'CONDOMINIO EDIFICIO SOL', 'sentido': 'saida',
                              'valor': {}, 'journal_ids': [], 'documento': '', 'partner_ids': []},
                'acao': {'linhas': [{'account_id': self.despesa.id, 'partner_id': False,
                                     'product_id': False, 'amount_type': 'percentage',
                                     'amount_string': '100', 'analytic': {}}]},
                'destino': 'pronto', 'trigger': 'manual',
                'company_ids': [self.empresas['A'].id]}
        api = self.api(self.operador)
        previa = api.regra_previa(vals)
        self.assertFalse(previa['erros'], previa)
        with self.assertRaises(AccessError):
            api.regra_salvar(vals, chave=k(), previa_token=previa['token'])
        ge = self.api(self.gestor)
        res = ge.regra_salvar(vals, chave=k(), previa_token=ge.regra_previa(vals)['token'])
        self.assertEqual(len(res['regra_ids']), 1)

    def test_regra_do_nucleo_sem_condicao_continua_editavel(self):
        """'Internal Transfers' of the chart (no condition, never proposed): renaming is free."""
        nucleo = self.env['account.reconcile.model'].sudo().create({
            'name': 'Internal Transfers X', 'company_id': self.empresas['A'].id,
            'line_ids': [Command.create({'amount_type': 'percentage', 'amount_string': '100',
                                         'account_id': self.despesa.id})]})
        nucleo.with_env(self.env_op()).write({'name': 'Internal Transfers Y'})
        self.assertEqual(nucleo.name, 'Internal Transfers Y')

    def test_plano_de_contas_em_empresa_nova(self):
        """A chart of accounts (with its reconcile models) loads in a new company by an
        administrator without the reconciliation roles."""
        admin = self.criar_usuario('gzc_aud_admin', 'base.group_system,account.group_account_manager')
        self.assertFalse(admin.has_group('gz_conciliacao.group_gzc_gestor'))
        env_admin = self.env(user=admin)
        empresa = env_admin['res.company'].sudo().create({'name': 'GZC nova empresa'})
        admin.sudo().write({'company_ids': [Command.link(empresa.id)]})
        env_admin = env_admin(context={'allowed_company_ids': [empresa.id]})
        env_admin['account.chart.template'].try_loading('generic_coa', empresa.with_env(env_admin),
                                                        install_demo=False)
        regras = self.env['account.reconcile.model'].sudo().search([('company_id', '=', empresa.id)])
        self.assertTrue(regras, "the chart's reconcile models were created")


# =============================================================================
# B-4 — channel label of the public API
# =============================================================================
@tagged('post_install', '-at_install', 'gzc_auditoria')
class TestB4Canal(AuditoriaCommon):

    def _decisao(self, linha, titulo):
        return {'acao': 'casar', 'aml_ids': titulo.ids}

    def test_api_publica_nao_aceita_rotulo_de_canal(self):
        linha, titulo = self.pronta(valor=222.0)
        api = self.api(self.operador)
        for canal in ('mcp', 'auto', 'lote', 'importacao', 'legado'):
            with self.subTest(canal=canal), self.assertRaises(UserError):
                api.aplicar(linha.id, self._decisao(linha, titulo), k(), canal=canal)
        for contexto in ({'gzc_canal_interno': 'mcp'}, {'gzc_canal_interno': True},
                         {'gzc_canal': 'mcp'}):
            with self.subTest(contexto=contexto), self.assertRaises(UserError):
                api.with_context(**contexto).aplicar(
                    linha.id, self._decisao(linha, titulo), k(), canal='mcp')
        self.assertFalse(linha.is_reconciled)
        res = api.aplicar(linha.id, self._decisao(linha, titulo), k())
        self.assertEqual(self.env['gzc.decisao'].browse(res['decisao_id']).canal, 'ui')


# =============================================================================
# Round 2 — N-1, N-2, B-7
# =============================================================================
@tagged('post_install', '-at_install', 'gzc_auditoria')
class TestRodada2(AuditoriaCommon):

    def env_op(self):
        return self.env(user=self.operador, context=dict(
            self.env.context, allowed_company_ids=self.empresas['A'].ids))

    def mapeamento(self, env, param, op='contains'):
        """Partner-mapping rule: one line with a partner and no account."""
        return env['account.reconcile.model'].with_company(self.empresas['A']).create({
            'name': 'Map %s' % param, 'company_id': self.empresas['A'].id,
            'match_label': op, 'match_label_param': param,
            'line_ids': [Command.create({'partner_id': self.cliente.id})]})

    # ------------------------------------------------------------------ N-1
    def test_n1_regex_julgada_pelo_comportamento(self):
        """Probes 12/12b: 'X|' and '(X)?' match any text; they passed as "not generic"."""
        for param in ('PADARIA SAO JOSE|', '(POSTO SAO JOSE)?', '.*', '(?:POSTO)*', r'\w+',
                      'PADARIA SAO JOSE|ENVIADO', 'TRANSF'):
            with self.subTest(param=param), self.assertRaises(ValidationError):
                self.mapeamento(self.env_op(), param, op='match_regex')
            with self.subTest(param=param, regra='lancar'), self.assertRaises(ValidationError):
                self.regra(self.env_op(), name='Any', match_label='match_regex',
                           match_label_param=param)
        regra = self.mapeamento(self.env_op(), r'\bPADARIA SAO JOSE\b|PANIFICADORA SAO JOSE',
                                op='match_regex')
        self.assertTrue(regra.mapped_partner_id)
        self.assertTrue(svc_regras.regex_generica('PADARIA SAO JOSE|'))
        self.assertTrue(svc_regras.regex_generica('(POSTO SAO JOSE)?'))
        self.assertFalse(svc_regras.regex_generica(r'\bPADARIA SAO JOSE\b|PANIFICADORA SAO JOSE'))

    def test_n1_mapeamento_do_operador_so_vira_pronto_apos_aprovacao(self):
        """Probe 12: a mapping rule of the Operator made an unrelated line Ready."""
        regra = self.mapeamento(self.env_op(), 'PADARIA SAO JOSE')
        self.assertEqual(regra.mapped_partner_id, self.cliente)
        titulo = self.titulo(777.0, parceiro=self.cliente, vencimento='2026-09-10')
        linha = self.criar_linha('A', valor=777.0, data='2026-09-10',
                                 texto='PIX RECEBIDO PADARIA SAO JOSE')
        sugestoes.recalcular(self.env, linhas=linha)
        sug = linha.gzc_sugestao_id
        self.assertEqual((sug.acao, sug.faixa_motor, sug.exibicao), ('casar', 'azul', 'confira'))
        res = self.api(self.operador).aplicar_lote([linha.id], k())
        self.assertNotIn(linha.id, res['feitas'])
        self.assertFalse(titulo.reconciled)
        self.assertFalse(regra.gzc_aprovada_por_id)
        # A Manager approves it: the same line becomes Ready.
        regra.with_user(self.gestor).action_gzc_aprovar()
        self.assertEqual(regra.gzc_aprovada_por_id, self.gestor)
        sugestoes.recalcular(self.env, linhas=linha)
        self.assertEqual(linha.gzc_sugestao_id.exibicao, 'pronto')
        # The Operator changes what it matches: the approval is withdrawn.
        regra.with_env(self.env_op()).write({'match_label_param': 'PADARIA SAO JOSE LTDA'})
        self.assertFalse(regra.gzc_aprovada_por_id)
        regra.with_user(self.gestor).action_gzc_aprovar()
        regra.line_ids.with_env(self.env_op()).write({'partner_id': self.partner_b.id})
        self.assertFalse(regra.gzc_aprovada_por_id, "changing the mapped partner withdraws it too")

    def test_n1_aprovacao_so_do_gestor(self):
        regra = self.mapeamento(self.env_op(), 'PADARIA SAO JOSE')
        with self.assertRaises(AccessError):
            regra.with_env(self.env_op()).write({'gzc_aprovada_por_id': self.operador.id})
        with self.assertRaises(AccessError):
            regra.with_env(self.env_op()).action_gzc_aprovar()
        with self.assertRaises(AccessError):
            self.env_op()['account.reconcile.model'].create({
                'name': 'Self-approved', 'company_id': self.empresas['A'].id,
                'match_label': 'contains', 'match_label_param': 'PANIFICADORA CENTRAL',
                'gzc_aprovada_por_id': self.operador.id,
                'line_ids': [Command.create({'partner_id': self.cliente.id})]})
        self.assertFalse(regra.gzc_aprovada_por_id)
        # Created by a Manager = approved by them; renaming keeps it.
        do_gestor = self.mapeamento(self.env(user=self.gestor, context=dict(
            self.env.context, allowed_company_ids=self.empresas['A'].ids)), 'PANIFICADORA NORTE')
        self.assertEqual(do_gestor.gzc_aprovada_por_id, self.gestor)
        do_gestor.with_env(self.env_op()).write({'name': 'Bakery'})
        self.assertEqual(do_gestor.gzc_aprovada_por_id, self.gestor)

    def test_n1_instalacao_aprova_regras_preexistentes(self):
        """V33: on a fresh install every rule that predates the module is approved (they were in
        use and nobody can be a Manager yet); the upgrade path keeps the strict criterion."""
        from odoo.addons.gz_conciliacao.hooks import aprovar_regras_existentes
        regra = self.mapeamento(self.env_op(), 'PADARIA SAO JOSE')
        self.assertFalse(regra.gzc_aprovada_por_id)
        aprovar_regras_existentes(self.env)
        self.assertFalse(regra.gzc_aprovada_por_id, "upgrade path must stay strict")
        aprovar_regras_existentes(self.env, todas=True)
        self.assertEqual(regra.gzc_aprovada_por_id, self.operador)

    # ------------------------------------------------------------------ N-2
    def test_n2_operador_so_le_importacao(self):
        """Probe 13: the Operator rewrote user/state/forced lines of an import."""
        journal = self.dados['A']['default_journal_bank']
        journal.bank_acc_number = '0001012345678'
        api = self.api(self.operador)
        ofx = gerar_ofx([('20260910', '100.00', 'PIX A', 'H1'), ('20260911', '-50.00', 'TARIFA', 'H2')],
                        '20260910', '20260911')
        previa = api.importar_previa(journal.id, 'h.ofx', base64.b64encode(ofx).decode())
        imp = self.env['gzc.importacao'].browse(api.importar(previa['token'], [], k())['importacao_id'])
        self.assertEqual((imp.user_id, imp.estado, imp.n_novas), (self.operador, 'importada', 2))
        self.assertEqual(imp.attachment_id.res_id, imp.id)
        imp_op = imp.with_env(self.env_op())
        self.assertTrue(imp_op.read(['estado']))
        with self.assertRaises(AccessError):
            imp_op.write({'user_id': self.gestor.id, 'n_forcadas': 0, 'forcadas_json': False,
                          'estado': 'desfeita'})
        with self.assertRaises(AccessError):
            self.env_op()['gzc.importacao'].create({
                'journal_id': journal.id, 'nome_arquivo': 'x.ofx', 'sha256': 'f' * 64,
                'formato': 'ofx'})
        self.assertEqual((imp.user_id, imp.estado), (self.operador, 'importada'))
        # Undoing goes through the service, which changes the state.
        self.assertTrue(api.desfazer_importacao(imp.id, k())['ok'])
        imp.invalidate_recordset()
        self.assertEqual((imp.estado, len(imp.linha_ids)), ('desfeita', 0))

    # ------------------------------------------------------------------ B-7
    def test_b7_conta_de_regra_antiga_generica_editavel(self):
        """Probe 14: an accountant without reconciliation role changes the account of an old
        generic rule (it does not change what the rule matches)."""
        antiga = self.env['account.reconcile.model'].sudo().create({
            'name': 'Old PIX', 'company_id': self.empresas['A'].id,
            'match_label': 'contains', 'match_label_param': 'PIX',
            'line_ids': [Command.create({'account_id': self.despesa.id, 'amount_type': 'percentage',
                                         'amount_string': '100'})]})
        contador = self.criar_usuario('gzc_r2_contador',
                                      'account.group_account_manager,account.group_account_basic')
        regra = antiga.with_user(contador).with_context(allowed_company_ids=self.empresas['A'].ids)
        regra.write({'name': 'Old PIX (renamed)'})
        receita = self.dados['A']['default_account_revenue']
        regra.write({'line_ids': [Command.update(antiga.line_ids.id, {'account_id': receita.id})]})
        regra.line_ids.write({'label': 'PIX'})
        self.assertEqual(antiga.line_ids.account_id, receita)
        for param in ('PIX ENVIADO', 'ENVIADO'):
            with self.subTest(param=param), self.assertRaises(ValidationError):
                regra.write({'match_label_param': param})
