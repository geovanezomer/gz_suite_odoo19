# -*- coding: utf-8 -*-
import re
from datetime import date, timedelta

from freezegun import freeze_time
from psycopg2 import IntegrityError

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.gz_conciliacao.models import _selecoes
from odoo.addons.gz_conciliacao.motor import tipos

from .common_gzc import GzcCommon

CNPJ_B = '11.222.333/0001-81'


def _normalizar_sql(texto):
    return re.sub(r'\s+', ' ', texto).strip().lower()


@tagged('post_install', '-at_install')
class TestIndices(GzcCommon):
    """The SQL objects of decisao_admin §2.2 exist with the right definition (pg_indexes)."""

    ESPERADOS = {
        'account_bank_statement_line_gzc_fitid_unico':
            'create unique index account_bank_statement_line_gzc_fitid_unico on '
            'public.account_bank_statement_line using btree (journal_id, gzc_fitid) '
            'where (gzc_fitid is not null)',
        'account_bank_statement_line_gzc_company_estado_idx':
            'create index account_bank_statement_line_gzc_company_estado_idx on '
            'public.account_bank_statement_line using btree (company_id, gzc_estado, internal_index)',
        'gzc_importacao_sha256_unico':
            'create unique index gzc_importacao_sha256_unico on public.gzc_importacao using btree '
            "(journal_id, sha256) where ((estado)::text = 'importada'::text)",
        'gzc_sugestao_linha_unica':
            'create unique index gzc_sugestao_linha_unica on public.gzc_sugestao using btree '
            '(statement_line_id)',
        'gzc_sugestao_company_exibicao_idx':
            'create index gzc_sugestao_company_exibicao_idx on public.gzc_sugestao using btree '
            '(company_id, exibicao)',
        'gzc_decisao_linha_chave_unica':
            'create unique index gzc_decisao_linha_chave_unica on public.gzc_decisao using btree '
            '(statement_line_id, chave)',
        'gzc_decisao_company_canal_idx':
            'create index gzc_decisao_company_canal_idx on public.gzc_decisao using btree '
            '(company_id, canal, create_date)',
        'gzc_decisao_company_revisar_idx':
            'create index gzc_decisao_company_revisar_idx on public.gzc_decisao using btree '
            '(company_id, revisar) where revisar',
        'gzc_lote_chave_unica':
            'create unique index gzc_lote_chave_unica on public.gzc_lote using btree '
            '(company_id, chave)',
        'gzc_padrao_chave_destino_unica':
            'create unique index gzc_padrao_chave_destino_unica on public.gzc_padrao using btree '
            '(company_id, sentido, tipo, chave, coalesce(destino_account_id, 0), '
            'coalesce(destino_partner_id, 0))',
        'gzc_padrao_evento_linha_padrao_tipo_unico':
            'create unique index gzc_padrao_evento_linha_padrao_tipo_unico on '
            'public.gzc_padrao_evento using btree (statement_line_id, padrao_id, tipo)',
        'gzc_par_empresa_par_unico':
            'create unique index gzc_par_empresa_par_unico on public.gzc_par_empresa using btree '
            '(company_id, company_par_id)',
    }

    def test_indices_com_definicao_exata(self):
        self.env.cr.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE indexname = ANY(%s)",
            [list(self.ESPERADOS)])
        encontrados = {nome: _normalizar_sql(defn) for nome, defn in self.env.cr.fetchall()}
        self.assertEqual(set(encontrados), set(self.ESPERADOS), "missing indexes")
        for nome, definicao in self.ESPERADOS.items():
            self.assertEqual(encontrados[nome], definicao, nome)

    def test_constraint_par_empresas_diferentes(self):
        self.env.cr.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'gzc_par_empresa_empresas_diferentes'")
        self.assertEqual(self.env.cr.fetchone()[0], 'CHECK ((company_id <> company_par_id))')

    def test_sem_sql_constraints(self):
        """Odoo 19: models.Constraint / Index / UniqueIndex only."""
        for nome in ('gzc.importacao', 'gzc.sugestao', 'gzc.decisao', 'gzc.lote', 'gzc.padrao',
                     'gzc.padrao.evento', 'gzc.par.empresa'):
            self.assertFalse(getattr(type(self.env[nome]), '_sql_constraints', None), nome)

    def test_fitid_unico_por_diario(self):
        self.criar_linha(gzc_fitid='F1')
        self.criar_linha(gzc_fitid=False)
        self.criar_linha(gzc_fitid=False)  # NULLs never collide
        outro_diario = self.dados['A']['default_journal_cash']
        self.env['account.bank.statement.line'].create({
            'journal_id': outro_diario.id, 'date': '2026-09-10', 'payment_ref': 'X',
            'amount': 1.0, 'gzc_fitid': 'F1'})
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self.criar_linha(gzc_fitid='F1')

    def test_sha256_unico_so_importacoes_vivas(self):
        journal = self.dados['A']['default_journal_bank']
        vals = {'journal_id': journal.id, 'nome_arquivo': 'a.ofx', 'sha256': 'ab' * 32,
                'formato': 'ofx'}
        primeira = self.env['gzc.importacao'].sudo().create(vals)
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self.env['gzc.importacao'].sudo().create(vals)
        primeira.estado = 'desfeita'
        primeira.flush_recordset()  # the partial unique index is checked by PostgreSQL
        segunda = self.env['gzc.importacao'].sudo().create(vals)
        self.assertEqual(segunda.company_id, self.empresas['A'])

    def test_importacao_nao_se_apaga(self):
        imp = self.env['gzc.importacao'].sudo().create({
            'journal_id': self.dados['A']['default_journal_bank'].id, 'nome_arquivo': 'a.csv',
            'sha256': 'cd' * 32, 'formato': 'csv'})
        with self.assertRaises(UserError):
            imp.unlink()

    def test_padrao_unico_com_destino_nulo(self):
        """COALESCE: two patterns with the same key and no account still collide."""
        vals = {'company_id': self.empresas['A'].id, 'sentido': 'saida', 'tipo': 'parceiro',
                'tipo_chave': 'texto', 'chave': 'POSTO SAO JOSE',
                'destino_partner_id': self.partner_a.id}
        self.env['gzc.padrao'].create(vals)
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self.env['gzc.padrao'].create(vals)
        # another destination is another pattern
        self.env['gzc.padrao'].create(dict(vals, destino_partner_id=self.partner_b.id))

    def test_sugestao_unica_por_linha(self):
        linha = self.criar_linha()
        # Suggestions are written by the service as superuser (audit A-1).
        self.env['gzc.sugestao'].sudo().create({'statement_line_id': linha.id})
        self.assertEqual(linha.gzc_sugestao_id.statement_line_id, linha)
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self.env['gzc.sugestao'].sudo().create({'statement_line_id': linha.id})


@tagged('post_install', '-at_install')
class TestSelecoes(GzcCommon):

    def test_chaves_iguais_ao_motor(self):
        self.assertEqual({k for k, _ in _selecoes.FAIXAS}, set(tipos.FAIXAS))
        self.assertEqual({k for k, _ in _selecoes.EXIBICOES}, set(tipos.EXIBICOES))
        self.assertEqual({k for k, _ in _selecoes.ACOES}, set(tipos.ACOES))
        self.assertEqual({k for k, _ in _selecoes.SENTIDOS}, set(tipos.SENTIDOS))
        self.assertEqual({k for k, _ in _selecoes.SENTIDOS_REGRA}, set(tipos.SENTIDOS_REGRA))
        Padrao = self.env['gzc.padrao']
        self.assertEqual({k for k, _ in Padrao._fields['tipo'].selection}, set(tipos.TIPOS_PADRAO))
        self.assertEqual({k for k, _ in Padrao._fields['tipo_chave'].selection},
                         set(tipos.TIPOS_CHAVE))
        self.assertEqual({k for k, _ in Padrao._fields['estado'].selection},
                         set(tipos.ESTADOS_PADRAO))
        destino = self.env['account.reconcile.model']._fields['gzc_destino'].selection
        self.assertEqual({k for k, _ in destino}, set(tipos.DESTINOS_REGRA))


@tagged('post_install', '-at_install')
class TestDecisaoImutavel(GzcCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.linha = cls.criar_linha()
        cls.decisao = cls.env['gzc.decisao'].sudo().create({
            'statement_line_id': cls.linha.id, 'acao': 'lancar', 'resultado': 'manual',
            'canal': 'ui', 'valor': 100.0, 'chave': 'k-1'})
        cls.gestor = cls.criar_usuario('gzc_gestor_mod', 'gz_conciliacao.group_gzc_gestor')
        cls.admin_sis = cls.criar_usuario(
            'gzc_sistema_mod', 'base.group_system,gz_conciliacao.group_gzc_operador')

    def test_empresa_e_diario_vem_da_linha(self):
        self.assertEqual(self.decisao.company_id, self.empresas['A'])
        self.assertEqual(self.decisao.journal_id, self.linha.journal_id)

    def test_write_fora_dos_campos_permitidos_recusado(self):
        # Even the superuser (the services) cannot change the decision itself.
        for campo, valor in (('valor', 1.0), ('acao', 'casar'), ('resultado', 'aceitou'),
                             ('user_id', self.gestor.id), ('chave', 'outra')):
            with self.subTest(campo=campo), self.assertRaises(UserError) as erro:
                self.decisao.sudo().write({campo: valor})
            self.assertIn(campo, str(erro.exception))
        # mixing an allowed and a forbidden field is refused as a whole
        with self.assertRaises(UserError):
            self.decisao.sudo().write({'revisar': True, 'valor': 2.0})
        # and a Manager has no write access at all (audit A-2: the services write the review)
        with self.assertRaises(AccessError):
            self.decisao.with_user(self.gestor).write({'revisar': True})
        self.assertFalse(self.decisao.revisar)
        self.assertEqual(self.decisao.valor, 100.0)

    def test_write_campos_de_revisao_permitido(self):
        agora = fields.Datetime.now()
        self.decisao.sudo().write({
            'revisar': False, 'revisado_por_id': self.gestor.id, 'revisado_em': agora})
        self.assertEqual(self.decisao.revisado_por_id, self.gestor)
        desfeita = self.env['gzc.decisao'].sudo().create({
            'statement_line_id': self.linha.id, 'acao': 'lancar', 'resultado': 'desfeita',
            'canal': 'ui', 'chave': 'k-2'})
        self.decisao.sudo().write({'decisao_desfeita_id': desfeita.id})
        # a reader may still comment (``_mail_post_access = 'read'``)
        self.decisao.with_user(self.gestor).message_post(body="reviewed")

    def test_unlink_so_sistema(self):
        with self.assertRaises(AccessError):
            self.decisao.with_user(self.gestor).unlink()
        self.decisao.with_user(self.admin_sis).unlink()
        self.assertFalse(self.decisao.exists())

    def test_unlink_recusado_mesmo_com_acl_liberada(self):
        """The ondelete guard does not rely on the ACL alone."""
        self.env['ir.model.access'].sudo().create({
            'name': 'test unlink gestor', 'model_id': self.env.ref('gz_conciliacao.model_gzc_decisao').id,
            'group_id': self.env.ref('gz_conciliacao.group_gzc_gestor').id,
            'perm_read': True, 'perm_unlink': True})
        with self.assertRaises(AccessError) as erro:
            self.decisao.with_user(self.gestor).unlink()
        self.assertIn('system administrator', str(erro.exception))

    def test_chave_repetida_na_mesma_linha(self):
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self.env['gzc.decisao'].sudo().create({
                'statement_line_id': self.linha.id, 'acao': 'lancar', 'resultado': 'manual',
                'canal': 'ui', 'chave': 'k-1'})

    def test_linha_com_decisao_nao_se_apaga(self):
        """CONC12 (finding 9): the line of a decision is never deleted (it used to leave the
        decision orphaned)."""
        linha = self.criar_linha(valor=5.0)
        decisao = self.env['gzc.decisao'].sudo().create({
            'statement_line_id': linha.id, 'acao': 'lancar', 'resultado': 'manual',
            'canal': 'ui', 'chave': 'k-x'})
        with self.assertRaisesRegex(UserError, 'cannot be deleted'):
            linha.sudo().unlink()
        self.assertTrue(linha.exists())
        self.assertEqual(decisao.statement_line_id, linha)


@tagged('post_install', '-at_install')
class TestEstadoLinha(GzcCommon):

    def test_pendente_por_padrao(self):
        self.assertEqual(self.criar_linha().gzc_estado, 'pendente')

    def test_adiada_so_com_data_futura(self):
        linha = self.criar_linha()
        hoje = fields.Date.context_today(linha)
        linha.gzc_adiada_ate = hoje + timedelta(days=1)
        self.assertEqual(linha.gzc_estado, 'adiada')
        linha.gzc_adiada_ate = hoje
        self.assertEqual(linha.gzc_estado, 'pendente')
        linha.gzc_adiada_ate = hoje - timedelta(days=3)
        self.assertEqual(linha.gzc_estado, 'pendente')

    def test_conciliada(self):
        linha = self.conciliar_linha(self.criar_linha())
        self.assertTrue(linha.is_reconciled)
        self.assertEqual(linha.gzc_estado, 'conciliada')

    def test_conciliada_vence_adiada(self):
        linha = self.criar_linha(gzc_adiada_ate=date.today() + timedelta(days=5))
        self.assertEqual(linha.gzc_estado, 'adiada')
        self.conciliar_linha(linha)
        self.assertEqual(linha.gzc_estado, 'conciliada')

    def test_aguardando_par_ate_as_duas_pontas(self):
        linha_a = self.criar_linha('A', valor=-500.0, texto='TED MESMA TITULARIDADE')
        linha_b = self.criar_linha('B', valor=500.0, texto='TED MESMA TITULARIDADE')
        self.conciliar_linha(linha_a)
        linha_a.gzc_linha_par_id = linha_b
        linha_b.sudo().gzc_linha_par_id = linha_a
        self.assertEqual(linha_a.gzc_estado, 'aguardando_par')
        self.assertEqual(linha_b.sudo().gzc_estado, 'aguardando_par')
        # the other side gets reconciled: both recomputed through the pair dependency
        self.conciliar_linha(linha_b)
        self.assertEqual(linha_b.sudo().gzc_estado, 'conciliada')
        self.assertEqual(linha_a.gzc_estado, 'conciliada')

    def test_campos_gzc_nao_reescrevem_o_lancamento(self):
        """None of the gzc_* fields triggers _synchronize_to_moves."""
        linha = self.conciliar_linha(self.criar_linha())
        antes = linha.move_id.line_ids.read(['account_id', 'balance'])
        linha.write({
            'gzc_adiada_motivo': 'x', 'gzc_responsavel_id': self.env.user.id,
            'gzc_possivel_duplicata': True, 'gzc_fitid': 'Z9',
        })
        self.assertEqual(linha.move_id.line_ids.read(['account_id', 'balance']), antes)
        self.assertTrue(linha.is_reconciled)
        self.assertEqual(linha.move_id.state, 'posted')

    def test_reabrir_adiadas_vencidas(self):
        hoje = date(2026, 10, 1)
        with freeze_time(hoje):
            vence = self.criar_linha(gzc_adiada_ate=hoje + timedelta(days=1))
            futura = self.criar_linha(gzc_adiada_ate=hoje + timedelta(days=10))
            self.assertEqual((vence | futura).mapped('gzc_estado'), ['adiada', 'adiada'])
        with freeze_time(hoje + timedelta(days=2)):
            # "today" is not a dependency: the stored value only changes with the job
            self.assertEqual(vence.gzc_estado, 'adiada')
            feitas, restantes = self.env['account.bank.statement.line']._gzc_reabrir_adiadas()
            self.assertGreaterEqual(feitas, 1)
            self.assertEqual(restantes, 0)
            self.assertFalse(vence.gzc_adiada_ate)
            self.assertEqual(vence.gzc_estado, 'pendente')
            self.assertEqual(futura.gzc_estado, 'adiada')

    def test_reabrir_adiadas_em_lotes(self):
        hoje = date(2026, 10, 1)
        with freeze_time(hoje):
            linhas = self.env['account.bank.statement.line']
            for i in range(3):
                linhas |= self.criar_linha(valor=10.0 + i, gzc_adiada_ate=hoje + timedelta(days=1))
        with freeze_time(hoje + timedelta(days=1)):
            Linha = self.env['account.bank.statement.line']
            feitas, restantes = Linha._gzc_reabrir_adiadas(limite=2)
            self.assertEqual((feitas, restantes), (2, 1))
            feitas, restantes = Linha._gzc_reabrir_adiadas(limite=2)
            self.assertEqual((feitas, restantes), (1, 0))
        self.assertEqual(set(linhas.mapped('gzc_estado')), {'pendente'})

    def test_cron_declarado(self):
        cron = self.env.ref('gz_conciliacao.ir_cron_gzc_reabrir_adiadas')
        self.assertEqual(cron.code.strip(), 'model._cron_gzc_reabrir_adiadas()')
        self.assertTrue(hasattr(self.env['account.bank.statement.line'], '_cron_gzc_reabrir_adiadas'))


@tagged('post_install', '-at_install')
class TestParEmpresa(GzcCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresas['B'].vat = CNPJ_B
        cls.conta_a = cls.dados['A']['default_account_assets']
        cls.conta_b = cls.dados['B']['default_account_assets']
        cls.Par = cls.env['gzc.par.empresa'].with_context(
            allowed_company_ids=cls.todas_empresas.ids)

    def _vals(self, origem, destino, **extra):
        conta = self.dados[origem]['default_account_assets']
        return {'company_id': self.empresas[origem].id, 'company_par_id': self.empresas[destino].id,
                'account_id': conta.id, **extra}

    def test_padroes_parceiro_e_raiz(self):
        par = self.Par.create(self._vals('A', 'B'))
        self.assertFalse(par.active)
        self.assertEqual(par.partner_id, self.empresas['B'].partner_id)
        self.assertEqual(par.documento_raiz, '11222333')
        self.empresas['B'].vat = False
        self.assertFalse(par.documento_raiz)

    def test_ativar_sem_inverso_recusado(self):
        with self.assertRaises(ValidationError):
            self.Par.create(self._vals('A', 'B', active=True))
        par = self.Par.create(self._vals('A', 'B'))
        with self.assertRaises(ValidationError):
            par.active = True
        with self.assertRaises(ValidationError):
            par.action_ativar()  # inverse does not exist

    def test_ativar_com_inverso_inativo_recusado(self):
        par = self.Par.create(self._vals('A', 'B'))
        self.Par.create(self._vals('B', 'A'))
        with self.assertRaises(ValidationError):
            par.write({'active': True})

    def test_ativar_e_desativar_juntos(self):
        ab = self.Par.create(self._vals('A', 'B'))
        ba = self.Par.create(self._vals('B', 'A'))
        ab.action_ativar()
        self.assertTrue(ab.active and ba.active)
        with self.assertRaises(ValidationError):
            ba.write({'active': False})  # would leave A→B active alone
        ba.action_desativar()
        self.assertFalse(ab.active or ba.active)

    def test_criar_os_dois_ativos_numa_chamada(self):
        pares = self.Par.create([self._vals('A', 'C', active=True), self._vals('C', 'A', active=True)])
        self.assertEqual(pares.mapped('active'), [True, True])

    def test_par_duplicado_e_consigo_mesma(self):
        self.Par.create(self._vals('A', 'D'))
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self.Par.create(self._vals('A', 'D'))
        with self.assertRaises(Exception), mute_logger('odoo.sql_db'), self.env.cr.savepoint():
            self.Par.create(self._vals('A', 'A'))

    def test_conta_de_outra_empresa_recusada(self):
        with self.assertRaises(UserError):
            self.Par.create(dict(self._vals('A', 'B'), account_id=self.conta_b.id))


@tagged('post_install', '-at_install')
class TestConfiguracao(GzcCommon):

    def test_padroes_da_politica(self):
        empresa = self.empresas['C']
        self.assertEqual(
            (empresa.gzc_tol_valor, empresa.gzc_dif_abs, empresa.gzc_dif_pct, empresa.gzc_janela_antes,
             empresa.gzc_janela_depois, empresa.gzc_janela_verde, empresa.gzc_teto_pronto,
             empresa.gzc_exigir_parceiro, empresa.gzc_lote_max, empresa.gzc_precisao_min,
             empresa.gzc_disjuntor_min, empresa.gzc_disjuntor_ativo),
            (0.0, 1.0, 0.5, 90, 30, 10, 5000.0, True, 200, 98.0, 50, False))

    def test_settings_related_gravam_na_empresa(self):
        empresa = self.empresas['B']
        conta = self.dados['B']['default_account_expense']
        settings = self.env['res.config.settings'].with_company(empresa).create({
            'gzc_dif_abs': 2.5, 'gzc_lote_max': 50, 'gzc_conta_tarifa_id': conta.id,
            'gzc_exigir_parceiro': False})
        settings.execute()
        self.assertEqual(empresa.gzc_dif_abs, 2.5)
        self.assertEqual(empresa.gzc_lote_max, 50)
        self.assertEqual(empresa.gzc_conta_tarifa_id, conta)
        self.assertFalse(empresa.gzc_exigir_parceiro)
        self.assertEqual(self.empresas['A'].gzc_lote_max, 200, "other companies untouched")

    def test_settings_abre_pares_da_empresa(self):
        settings = self.env['res.config.settings'].with_company(self.empresas['B']).create({})
        acao = settings.action_gzc_abrir_pares()
        self.assertEqual(acao['res_model'], 'gzc.par.empresa')
        self.assertEqual(acao['domain'], [('company_id', '=', self.empresas['B'].id)])

    def test_todos_os_campos_de_politica_tem_ajuda(self):
        campos = [f for n, f in self.env['res.company']._fields.items() if n.startswith('gzc_')]
        self.assertGreaterEqual(len(campos), 18)
        for campo in campos:
            self.assertTrue(campo.help, campo.name)

    def test_politica_invalida_recusada(self):
        empresa = self.empresas['D']
        for vals in ({'gzc_dif_abs': -1}, {'gzc_janela_antes': -5}, {'gzc_lote_max': 0},
                     {'gzc_precisao_min': 101}):
            with self.subTest(vals=vals), self.assertRaises(ValidationError):
                empresa.write(vals)

    def test_conta_de_diferenca_de_outra_empresa_recusada(self):
        with self.assertRaises(UserError):
            self.empresas['A'].gzc_conta_tarifa_id = self.dados['B']['default_account_expense']

    def test_diario_abre_a_tela(self):
        journal = self.dados['A']['default_journal_bank']
        acao = journal.action_gzc_conciliar()
        self.assertEqual(acao['type'], 'ir.actions.client')
        self.assertEqual(acao['tag'], 'gz_conciliacao.conciliar')
        self.assertEqual(acao['params']['journal_ids'], [journal.id])
        self.assertEqual(acao['context']['default_journal_id'], journal.id)


@tagged('post_install', '-at_install')
class TestRegra(GzcCommon):

    def _regra(self, **vals):
        return self.env['account.reconcile.model'].create({
            'name': 'Tarifa', 'match_label': 'contains', 'match_label_param': 'TARIFA',
            'line_ids': [Command.create({'account_id': self.dados['A']['default_account_expense'].id})],
            **vals})

    def test_padroes(self):
        regra = self._regra()
        self.assertEqual((regra.gzc_sentido, regra.gzc_destino), ('ambos', 'sugerir'))
        self.assertFalse(regra.gzc_usa_imposto)
        self.assertEqual((regra.gzc_disparos_30d, regra.gzc_precisao_30d), (0, 0.0))

    def test_usa_imposto(self):
        regra = self._regra()
        regra.line_ids.tax_ids = self.tax_purchase_a
        self.assertTrue(regra.gzc_usa_imposto)
        regra.line_ids.tax_ids = False
        self.assertFalse(regra.gzc_usa_imposto)

    def test_documento_normalizado_e_validado(self):
        regra = self._regra(gzc_documento=CNPJ_B)
        self.assertEqual(regra.gzc_documento, '11222333000181')
        regra.gzc_documento = '529.982.247-25'
        self.assertEqual(regra.gzc_documento, '52998224725')
        with self.assertRaises(ValidationError):
            regra.gzc_documento = '11.222.333/0001-82'

    def test_produto_na_linha(self):
        regra = self._regra()
        regra.line_ids.gzc_product_id = self.product_a
        self.assertEqual(regra.line_ids.gzc_product_id, self.product_a)

    def test_metricas_30_dias(self):
        regra = self._regra()
        Decisao = self.env['gzc.decisao'].sudo()
        base = {'acao': 'lancar', 'canal': 'ui', 'regra_id': regra.id,
                'company_id': self.empresas['A'].id}
        for i, resultado in enumerate(['aceitou'] * 3 + ['ajustou', 'desfeita']):
            Decisao.create(dict(base, resultado=resultado, chave=f'm{i}'))
        Decisao.create(dict(base, resultado='aceitou', canal='legado', chave='leg'))
        antiga = Decisao.create(dict(base, resultado='aceitou', chave='old'))
        self.env.cr.execute("UPDATE gzc_decisao SET create_date = now() - interval '40 days' "
                            "WHERE id = %s", [antiga.id])
        antiga.invalidate_recordset()
        regra.invalidate_recordset(['gzc_disparos_30d', 'gzc_precisao_30d'])
        # 4 uses (3 accepted + 1 adjusted); 1 undo -> (3 - 1) / 4
        self.assertEqual(regra.gzc_disparos_30d, 4)
        self.assertAlmostEqual(regra.gzc_precisao_30d, 50.0)
