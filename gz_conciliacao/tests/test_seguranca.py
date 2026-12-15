# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.gz_conciliacao.services import auditoria

from .common_gzc import SIGLAS, GzcCommon

MODELOS_GZC = ('gzc.importacao', 'gzc.sugestao', 'gzc.decisao', 'gzc.lote', 'gzc.padrao',
               'gzc.padrao.evento', 'gzc.par.empresa')


@tagged('post_install', '-at_install')
class TestSegurancaMultiempresa(GzcCommon):
    """Five companies; a user of company A never reads gzc.* records of the others."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.operador_a = cls.criar_usuario('gzc_op_a', 'gz_conciliacao.group_gzc_operador', ('A',))
        cls.gestor_a = cls.criar_usuario('gzc_ge_a', 'gz_conciliacao.group_gzc_gestor', ('A',))
        cls.gestor_ab = cls.criar_usuario('gzc_ge_ab', 'gz_conciliacao.group_gzc_gestor', ('A', 'B'))
        cls.registros = {}
        for i, sigla in enumerate(SIGLAS):
            cls.registros[sigla] = cls._criar_registros(sigla, i)

    @classmethod
    def _criar_registros(cls, sigla, i):
        empresa = cls.empresas[sigla]
        dados = cls.dados[sigla]
        env = cls.env(su=True)
        linha = cls.criar_linha(sigla, valor=100.0 + i, gzc_fitid=f'FIT-{sigla}')
        importacao = env['gzc.importacao'].create({
            'journal_id': dados['default_journal_bank'].id, 'nome_arquivo': f'{sigla}.ofx',
            'sha256': f'{i:064d}', 'formato': 'ofx'})
        sugestao = env['gzc.sugestao'].create({'statement_line_id': linha.id})
        lote = env['gzc.lote'].create({'company_id': empresa.id, 'chave': 'L', 'tipo': 'confirmar'})
        decisao = env['gzc.decisao'].create({
            'statement_line_id': linha.id, 'acao': 'lancar', 'resultado': 'manual', 'canal': 'ui',
            'chave': 'D', 'lote_id': lote.id})
        padrao = env['gzc.padrao'].create({
            'company_id': empresa.id, 'sentido': 'entrada', 'tipo': 'parceiro',
            'tipo_chave': 'texto', 'chave': 'CLIENTE XPTO', 'destino_partner_id': cls.partner_a.id})
        evento = env['gzc.padrao.evento'].create({
            'padrao_id': padrao.id, 'statement_line_id': linha.id, 'decisao_id': decisao.id,
            'tipo': 'positivo'})
        outra = SIGLAS[(i + 1) % len(SIGLAS)]
        par = env['gzc.par.empresa'].create({
            'company_id': empresa.id, 'company_par_id': cls.empresas[outra].id,
            'account_id': dados['default_account_assets'].id})
        return {'gzc.importacao': importacao, 'gzc.sugestao': sugestao, 'gzc.decisao': decisao,
                'gzc.lote': lote, 'gzc.padrao': padrao, 'gzc.padrao.evento': evento,
                'gzc.par.empresa': par}

    def test_regras_globais_em_todos_os_modelos(self):
        for modelo in MODELOS_GZC:
            regras = self.env['ir.rule'].sudo().search([('model_id.model', '=', modelo)])
            with self.subTest(modelo=modelo):
                self.assertTrue(regras.filtered(
                    lambda r: r.domain_force.replace(' ', '') == "[('company_id','in',company_ids)]"
                    and not r.groups and r.active))

    def test_company_id_obrigatorio_e_indexado(self):
        for modelo in MODELOS_GZC:
            campo = self.env[modelo]._fields['company_id']
            with self.subTest(modelo=modelo):
                self.assertTrue(campo.required)
                self.assertTrue(campo.index)
                self.assertTrue(self.env[modelo]._check_company_auto)

    def test_usuario_da_a_so_le_a(self):
        for usuario in (self.operador_a, self.gestor_a):
            for modelo in MODELOS_GZC:
                Model = self.env[modelo].with_user(usuario).with_context(active_test=False)
                with self.subTest(usuario=usuario.login, modelo=modelo):
                    visiveis = Model.search([('id', 'in', [r[modelo].id for r in self.registros.values()])])
                    self.assertEqual(visiveis, self.registros['A'][modelo].with_user(usuario))
                    for sigla in SIGLAS[1:]:
                        with self.assertRaises(AccessError):
                            self.registros[sigla][modelo].with_user(usuario).read(['company_id'])

    def test_multiempresa_respeita_empresas_marcadas(self):
        """A user of A and B with only A selected does not see B (record rules use company_ids)."""
        decisoes = self.registros['A']['gzc.decisao'] | self.registros['B']['gzc.decisao']
        Decisao = self.env['gzc.decisao'].with_user(self.gestor_ab)
        so_a = Decisao.with_context(allowed_company_ids=[self.empresas['A'].id])
        self.assertEqual(so_a.search([('id', 'in', decisoes.ids)]).ids, self.registros['A']['gzc.decisao'].ids)
        ambas = Decisao.with_context(allowed_company_ids=[self.empresas['A'].id, self.empresas['B'].id])
        self.assertEqual(set(ambas.search([('id', 'in', decisoes.ids)]).ids), set(decisoes.ids))

    def test_nao_cria_em_outra_empresa(self):
        """Batches are written only by the audit service (audit A-2): the Operator creates
        none directly, in any company; the service records the real user."""
        for sigla in ('A', 'B'):
            with self.subTest(sigla=sigla), self.assertRaises(AccessError):
                self.env['gzc.lote'].with_user(self.operador_a).create({
                    'company_id': self.empresas[sigla].id, 'chave': 'X', 'tipo': 'confirmar'})
        env_op = self.env(user=self.operador_a,
                          context={'allowed_company_ids': self.empresas['A'].ids})
        lote, existia = auditoria.obter_lote(env_op, self.empresas['A'], 'X', 'confirmar')
        self.assertFalse(existia)
        self.assertEqual((lote.company_id, lote.user_id), (self.empresas['A'], self.operador_a))


@tagged('post_install', '-at_install')
class TestSegurancaGrupos(GzcCommon):
    """Operator × Manager (decisao_admin §2.6, V1)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.operador = cls.criar_usuario('gzc_op', 'gz_conciliacao.group_gzc_operador', ('A', 'B'))
        cls.gestor = cls.criar_usuario('gzc_ge', 'gz_conciliacao.group_gzc_gestor', ('A', 'B'))
        cls.conta_despesa = cls.dados['A']['default_account_expense']

    def _vals_regra(self, **extra):
        return {'name': 'Regra', 'match_label': 'contains', 'match_label_param': 'TARIFA',
                'line_ids': [Command.create({'account_id': self.conta_despesa.id})], **extra}

    def test_operador_herda_leitura_contabil(self):
        """V1: the Operator reads entries, open items and journals."""
        self.assertTrue(self.operador.has_group('account.group_account_basic'))
        self.assertTrue(self.operador.has_group('account.group_account_readonly'))
        aml = self.env['account.move.line'].with_user(self.operador)
        self.assertTrue(aml.has_access('read'))
        self.assertTrue(self.env['account.journal'].with_user(self.operador).has_access('read'))
        self.assertTrue(self.env['account.bank.statement.line'].with_user(self.operador).has_access('write'))

    def test_operador_nao_cria_regra_automatica(self):
        Regra = self.env['account.reconcile.model'].with_user(self.operador)
        with self.assertRaises(AccessError):
            Regra.create(self._vals_regra(trigger='auto_reconcile'))
        manual = Regra.create(self._vals_regra())
        self.assertEqual(manual.trigger, 'manual')
        with self.assertRaises(AccessError):
            manual.write({'trigger': 'auto_reconcile'})
        with self.assertRaises(AccessError):
            manual.action_set_auto_reconcile()
        self.assertEqual(manual.trigger, 'manual')

    def test_operador_nao_edita_regra_automatica(self):
        automatica = self.env['account.reconcile.model'].with_user(self.gestor).create(
            self._vals_regra(trigger='auto_reconcile'))
        como_operador = automatica.with_user(self.operador)
        with self.assertRaises(AccessError):
            como_operador.write({'match_label_param': 'TAR'})
        with self.assertRaises(AccessError):
            como_operador.write({'trigger': 'manual'})
        with self.assertRaises(AccessError):
            como_operador.line_ids.write({'amount_string': '50'})
        with self.assertRaises(AccessError):
            self.env['account.reconcile.model.line'].with_user(self.operador).create({
                'model_id': automatica.id, 'account_id': self.conta_despesa.id})
        with self.assertRaises(AccessError):
            como_operador.line_ids.unlink()

    def test_gestor_gerencia_regra_automatica(self):
        regra = self.env['account.reconcile.model'].with_user(self.gestor).create(self._vals_regra())
        regra.action_set_auto_reconcile()
        self.assertEqual(regra.trigger, 'auto_reconcile')
        regra.line_ids.amount_string = '50'
        regra.trigger = 'manual'

    def test_operador_le_mas_nao_escreve_par_de_empresas(self):
        Par = self.env['gzc.par.empresa']
        par = Par.create({
            'company_id': self.empresas['A'].id, 'company_par_id': self.empresas['B'].id,
            'account_id': self.dados['A']['default_account_assets'].id})
        self.assertTrue(par.with_user(self.operador).read(['account_id']))
        with self.assertRaises(AccessError):
            par.with_user(self.operador).write({'partner_id': self.partner_a.id})
        with self.assertRaises(AccessError):
            Par.with_user(self.operador).create({
                'company_id': self.empresas['A'].id, 'company_par_id': self.empresas['C'].id,
                'account_id': self.dados['A']['default_account_assets'].id})
        with self.assertRaises(AccessError):
            par.with_user(self.operador).unlink()
        par.with_user(self.gestor).write({'partner_id': self.partner_a.id})
        par.with_user(self.gestor).unlink()

    def test_operador_le_mas_nao_escreve_padrao(self):
        padrao = self.env['gzc.padrao'].create({
            'company_id': self.empresas['A'].id, 'sentido': 'saida', 'tipo': 'classificacao',
            'tipo_chave': 'texto', 'chave': 'POSTO SAO JOSE',
            'destino_account_id': self.conta_despesa.id})
        self.assertTrue(padrao.with_user(self.operador).read(['chave']))
        with self.assertRaises(AccessError):
            padrao.with_user(self.operador).write({'estado': 'revogado'})
        padrao.with_user(self.gestor).write({'estado': 'revogado'})

    def test_decisao_so_pelo_servico_gestor_revisa_pela_api_ninguem_apaga(self):
        """Audit A-2 (V25): Operator and Manager only read decisions; the service writes them
        with the real user, the review goes through the service, nobody deletes them."""
        linha = self.criar_linha()
        vals = {'statement_line_id': linha.id, 'acao': 'lancar', 'resultado': 'manual',
                'canal': 'ui', 'chave': 'op-1'}
        for usuario in (self.operador, self.gestor):
            with self.subTest(usuario=usuario.login), self.assertRaises(AccessError):
                self.env['gzc.decisao'].with_user(usuario).create(dict(vals))
        env_op = self.env(user=self.operador)
        decisao = auditoria.registrar_decisao(env_op, **vals)
        self.assertEqual(decisao.user_id, self.operador)
        for usuario in (self.operador, self.gestor):
            with self.subTest(usuario=usuario.login), self.assertRaises(AccessError):
                decisao.with_user(usuario).write({'revisar': True})
        auditoria.marcar_revisado(self.env(user=self.gestor), decisao)
        self.assertEqual(decisao.revisado_por_id, self.gestor)
        with self.assertRaises(UserError):
            decisao.sudo().write({'valor': 1.0})
        for usuario in (self.operador, self.gestor):
            with self.subTest(usuario=usuario.login), self.assertRaises(AccessError):
                decisao.with_user(usuario).unlink()

    def test_importacao_sem_unlink(self):
        """The import trail is read-only for Operator and Manager (audit N-2, V30): the import
        service writes it; nobody deletes it."""
        vals = {'journal_id': self.dados['A']['default_journal_bank'].id, 'nome_arquivo': 'x.ofx',
                'sha256': 'e' * 64, 'formato': 'ofx'}
        for usuario in (self.operador, self.gestor):
            with self.subTest(usuario=usuario.login), self.assertRaises(AccessError):
                self.env['gzc.importacao'].with_user(usuario).create(dict(vals))
        imp = self.env['gzc.importacao'].sudo().create(vals).sudo(False)
        for usuario in (self.operador, self.gestor):
            with self.subTest(usuario=usuario.login), self.assertRaises(AccessError):
                imp.with_user(usuario).write({'estado': 'desfeita'})
        imp.sudo().write({'estado': 'desfeita'})
        for usuario in (self.operador, self.gestor):
            with self.subTest(usuario=usuario.login), self.assertRaises(AccessError):
                imp.with_user(usuario).unlink()
        with self.assertRaises(UserError):
            imp.sudo().unlink()  # not even the superuser: undo instead

    def test_usuario_sem_grupo_nao_acessa(self):
        contador = self.criar_usuario('gzc_sem', 'account.group_account_user', ('A',))
        for modelo in ('gzc.sugestao', 'gzc.decisao', 'gzc.par.empresa', 'gzc.padrao', 'gzc.importacao'):
            with self.subTest(modelo=modelo):
                self.assertFalse(self.env[modelo].with_user(contador).has_access('read'))

    @mute_logger('odoo.addons.base.models.ir_rule')
    def test_menus(self):
        menu = self.env.ref('gz_conciliacao.menu_gzc_conciliar')
        config = self.env.ref('gz_conciliacao.menu_gzc_config')
        self.assertEqual(menu.group_ids, self.env.ref('gz_conciliacao.group_gzc_operador'))
        for xmlid in ('menu_gzc_decisao', 'menu_gzc_importacao', 'menu_gzc_padrao', 'menu_gzc_par_empresa'):
            self.assertEqual(self.env.ref(f'gz_conciliacao.{xmlid}').parent_id, config)
        self.assertEqual(config.group_ids, self.env.ref('gz_conciliacao.group_gzc_gestor'))
