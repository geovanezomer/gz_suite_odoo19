# -*- coding: utf-8 -*-
"""T14: switch-over of the old reconciliation to gz_conciliacao.

Old data is created through the ORM of gz_financeiro_br / gz_mcp (their
fields and models), then the bridge's ``post_init_hook`` runs on it. Against
the code without the bridge every assertion below fails: no ``gzc_*`` value
is filled, the old menus are visible, the old actions open the old lists and
the old entry points still run the old engine.
"""
import base64
import hashlib
import json
from contextlib import nullcontext
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged
from odoo.tools import SQL

from odoo.addons.gz_conciliacao.tests.common_gzc import GzcCommon
from odoo.addons.gz_conciliacao_financeiro_br import hooks

OFX = b"OFXHEADER:100\nDATA:OFXSGML\n<OFX><BANKTRANLIST><STMTTRN><FITID>F1</FITID></STMTTRN></OFX>"


@tagged('post_install', '-at_install', 'gzc_t14')
class TestMigracao(GzcCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.diario_a = cls.dados['A']['default_journal_bank']
        cls.despesa_a = cls.dados['A']['default_account_expense']
        hoje = fields.Date.today()
        cls.adiada_ate = hoje + timedelta(days=7)
        Importado = env['gz.extrato.importado'].sudo()
        cls.imp1 = Importado.create({
            'nome_arquivo': 'extrato_set.ofx', 'arquivo': base64.b64encode(OFX),
            'formato': 'ofx', 'journal_id': cls.diario_a.id, 'data_inicio': '2026-09-01',
            'data_fim': '2026-09-30', 'saldo_final': 1234.56, 'duplicadas_puladas': 1,
        })
        # Undone import: its lines were deleted, nothing skipped.
        cls.imp_desfeita = Importado.create({
            'nome_arquivo': 'apagado.ofx', 'arquivo': base64.b64encode(b'outro arquivo'),
            'formato': 'ofx', 'journal_id': cls.diario_a.id,
        })
        # Same file imported again in the same journal, with a line: cannot share the sha256.
        cls.imp_repetida = Importado.create({
            'nome_arquivo': 'extrato_set_de_novo.ofx', 'arquivo': base64.b64encode(OFX),
            'formato': 'ofx', 'journal_id': cls.diario_a.id,
        })
        cls.l_fitid1 = cls.criar_linha('A', 100.0, texto='PIX RECEBIDO JOAO', gz_fitid='F1',
                                       gz_importacao_id=cls.imp1.id)
        cls.l_fitid2 = cls.criar_linha('A', -50.0, texto='PIX ENVIADO MARIA', gz_fitid='F2',
                                       gz_importacao_id=cls.imp1.id)
        cls.l_repetida = cls.criar_linha('A', 77.0, texto='DEPOSITO', gz_fitid='F7',
                                         gz_importacao_id=cls.imp_repetida.id)
        # A line imported by the new importer already holds FITID F2 in the same journal.
        cls.l_nova_f2 = cls.criar_linha('A', -50.0, texto='PIX ENVIADO MARIA', gzc_fitid='F2')
        # Same FITID in another journal (company B) is not a conflict.
        cls.l_b_f1 = cls.criar_linha('B', 100.0, texto='PIX RECEBIDO', gz_fitid='F1')
        cls.l_adiada = cls.criar_linha('A', -30.0, texto='BOLETO SEM NOTA',
                                       gz_adiada_ate=cls.adiada_ate,
                                       gz_adiada_motivo='Aguardando nota')
        cls.l_adiada_vencida = cls.criar_linha('A', -31.0, texto='OUTRO BOLETO',
                                               gz_adiada_ate=hoje - timedelta(days=1))
        cls.l_cc = cls.criar_linha('A', -12.5, texto='PEDAGIO RODOVIA',
                                   gz_cc_account_id=cls.despesa_a.id)
        cls.l_resolvida = cls.conciliar_linha(cls.criar_linha('A', 10.0, texto='RENDIMENTO'))
        cls.l_resolvida.sudo().write({'gz_resolucao': 'aceita', 'gz_resolucao_confianca': 95,
                                      'gz_resolucao_em': '2026-09-15 10:00:00'})
        # History for the rule direction: a reconciled outgoing TARIFA line on the rule account.
        cls.l_tarifa = cls.conciliar_linha(cls.criar_linha('A', -9.9, texto='TARIFA PACOTE'),
                                           conta=cls.despesa_a)
        cls.regra = env['account.reconcile.model'].sudo().create({
            'name': 'Tarifa bancaria', 'company_id': cls.empresas['A'].id,
            'match_label': 'contains', 'match_label_param': 'TARIFA',
            'line_ids': [(0, 0, {'account_id': cls.despesa_a.id, 'amount_type': 'percentage',
                                 'amount_string': '100'})],
        })
        cls.decisao_mcp = None
        if 'gz.conciliacao.decisao' in env:
            cls.decisao_mcp = env['gz.conciliacao.decisao'].sudo().create({
                'statement_line_id': cls.l_tarifa.id, 'origem': 'manual', 'aceita': False,
                'account_id': cls.despesa_a.id, 'company_id': cls.empresas['A'].id,
                'valor': 9.9, 'decidido_em': '2026-09-20 08:00:00',
            })

    # ------------------------------------------------------------------ helpers
    def _rodar(self):
        hooks.post_init_hook(self.env)
        self.env.invalidate_all()
        return json.loads(self.env['ir.config_parameter'].sudo().get_param(hooks.PARAM_MIGRACAO))

    def _contagens_gzc(self):
        return (self.env['gzc.importacao'].sudo().search_count([]),
                self.env['gzc.decisao'].sudo().search_count([]),
                self.env['gzc.sugestao'].sudo().search_count([]),
                self.env['ir.attachment'].sudo().search_count([('res_model', '=', 'gzc.importacao')]))

    # --------------------------------------------------------------- migration
    def test_contagens_origem_igual_destino(self):
        r = self._rodar()
        self.assertTrue(r['executado_em'])
        for item in ('importacoes', 'adiadas', 'cash_coding', 'decisoes_resolucao'):
            self.assertEqual(r[item]['origem'], r[item]['destino'], item)
            self.assertTrue(r[item]['origem'], item)
        self.assertEqual(r['importacoes']['linhas_origem'], r['importacoes']['linhas_destino'])
        self.assertEqual(r['fitid']['origem'], r['fitid']['destino'] + r['fitid']['conflitos'])
        if self.decisao_mcp:
            self.assertEqual(r['decisoes_mcp']['origem'], r['decisoes_mcp']['destino'])
            self.assertGreaterEqual(r['decisoes_mcp']['origem'], 1)

    def test_fitid_copiado_e_conflito_registrado(self):
        r = self._rodar()
        self.assertEqual(self.l_fitid1.gzc_fitid, 'F1')
        self.assertEqual(self.l_b_f1.gzc_fitid, 'F1', "same FITID in another journal is fine")
        self.assertFalse(self.l_fitid2.gzc_fitid, "F2 is taken in the journal: not copied")
        self.assertEqual(self.l_nova_f2.gzc_fitid, 'F2', "the existing value is never touched")
        self.assertIn(self.l_fitid2.id, r['fitid']['conflito_ids'])
        self.assertEqual(r['fitid']['conflitos'], 1)

    def test_fitid_duplicado_no_mesmo_diario_copia_o_primeiro(self):
        """Old base without the old unique constraint (it can fail silently on install)."""
        cr = self.env.cr
        cr.execute(SQL("""
            SELECT conname FROM pg_constraint
             WHERE conrelid = 'account_bank_statement_line'::regclass
               AND pg_get_constraintdef(oid) ILIKE %s""", '%gz_fitid%'))
        for (nome,) in cr.fetchall():
            cr.execute(SQL("ALTER TABLE account_bank_statement_line DROP CONSTRAINT %s",
                           SQL.identifier(nome)))
        a = self.criar_linha('A', 5.0, texto='DUP A')
        b = self.criar_linha('A', 5.0, texto='DUP B')
        cr.execute(SQL("UPDATE account_bank_statement_line SET gz_fitid = 'DUP' WHERE id IN %s",
                       (a.id, b.id)))
        r = hooks.migrar_fitid(self.env)
        self.env.invalidate_all()
        primeiro, segundo = sorted([a, b], key=lambda l: l.id)
        self.assertEqual(primeiro.gzc_fitid, 'DUP')
        self.assertFalse(segundo.gzc_fitid)
        self.assertIn(segundo.id, r['conflito_ids'])

    def test_importacao_com_arquivo_sha256_e_linhas(self):
        self._rodar()
        Imp = self.env['gzc.importacao'].sudo()
        imp = Imp.search([('legado_extrato_id', '=', self.imp1.id)])
        self.assertEqual(len(imp), 1)
        self.assertEqual(imp.sha256, hashlib.sha256(OFX).hexdigest())
        self.assertEqual(imp.attachment_id.raw, OFX)
        self.assertEqual((imp.estado, imp.formato, imp.journal_id), ('importada', 'legado', self.diario_a))
        self.assertEqual((imp.n_novas, imp.n_dup_fitid, imp.n_arquivo), (2, 1, 3))
        self.assertAlmostEqual(imp.saldo_final_arquivo, 1234.56)
        self.assertFalse(imp.statement_id, "no statement is created retroactively")
        self.assertEqual(imp.linha_ids, self.l_fitid1 | self.l_fitid2)
        desfeita = Imp.search([('legado_extrato_id', '=', self.imp_desfeita.id)])
        self.assertEqual(desfeita.estado, 'desfeita')
        repetida = Imp.search([('legado_extrato_id', '=', self.imp_repetida.id)])
        self.assertEqual(repetida.estado, 'importada')
        self.assertNotEqual(repetida.sha256, imp.sha256, "unique (journal, sha256) respected")
        self.assertEqual(repetida.avisos_json['sha256_real'], imp.sha256)
        self.assertEqual(self.l_repetida.gzc_importacao_id, repetida)

    def test_adiadas_copiadas_e_estado_recalculado(self):
        self._rodar()
        self.assertEqual(self.l_adiada.gzc_adiada_ate, self.adiada_ate)
        self.assertEqual(self.l_adiada.gzc_adiada_motivo, 'Aguardando nota')
        self.assertEqual(self.l_adiada.gzc_estado, 'adiada')
        self.assertFalse(self.l_adiada_vencida.gzc_adiada_ate, "past date = back in the queue")
        self.assertEqual(self.l_adiada_vencida.gzc_estado, 'pendente')

    def test_cash_coding_vira_sugestao_confira(self):
        self._rodar()
        sug = self.env['gzc.sugestao'].sudo().search([('statement_line_id', '=', self.l_cc.id)])
        self.assertEqual(len(sug), 1)
        self.assertEqual((sug.acao, sug.faixa_motor, sug.exibicao, sug.pronto),
                         ('lancar', 'azul', 'confira', False))
        rateio = sug.dados['alvo']['rateio']
        self.assertEqual(rateio[0]['account_id'], self.despesa_a.id)
        self.assertEqual(rateio[0]['valor'], -1250)
        self.assertEqual((sug.dados['origem'], sug.dados['legado']), ('manual', 'gz_cc'))

    def test_decisoes_legado(self):
        self._rodar()
        Decisao = self.env['gzc.decisao'].sudo()
        d = Decisao.search([('statement_line_id', '=', self.l_resolvida.id),
                            ('chave', '=', hooks.CHAVE_RESOLUCAO)])
        self.assertEqual(len(d), 1)
        self.assertEqual((d.canal, d.resultado, d.acao, d.company_id),
                         ('legado', 'aceitou', 'lancar', self.empresas['A']))
        self.assertEqual(d.move_ids, self.l_resolvida.move_id)
        self.assertEqual(fields.Datetime.to_string(d.create_date), '2026-09-15 10:00:00')
        if self.decisao_mcp:
            dm = Decisao.search([('chave', '=', 'legado:decisao:%d' % self.decisao_mcp.id)])
            self.assertEqual((dm.canal, dm.resultado, dm.acao), ('legado', 'manual', 'lancar'))
            self.assertEqual(dm.statement_line_id, self.l_tarifa)

    def test_memoria_antiga_nao_migra_e_sentido_inferido(self):
        r = self._rodar()
        self.assertEqual(self.env['gzc.padrao'].sudo().search_count([]), 0,
                         "old memory is not copied: the rebuild cron learns from the entries")
        self.assertEqual(self.regra.gzc_sentido, 'saida')
        self.assertIn(self.regra.id, [i['id'] for i in r['regras_sentido']['inferidas']])
        pendentes = self.env['ir.config_parameter'].sudo().get_param(
            'gz_conciliacao.reconstruir_pendentes') or ''
        self.assertIn(str(self.empresas['A'].id), pendentes.split(','))

    def test_idempotente(self):
        self._rodar()
        antes = self._contagens_gzc()
        estado = (self.l_fitid1.gzc_fitid, self.l_adiada.gzc_adiada_ate, self.regra.gzc_sentido)
        r2 = self._rodar()
        self.assertEqual(self._contagens_gzc(), antes, "second run duplicated records")
        self.assertEqual((self.l_fitid1.gzc_fitid, self.l_adiada.gzc_adiada_ate,
                          self.regra.gzc_sentido), estado)
        for item in ('importacoes', 'cash_coding', 'decisoes_resolucao', 'decisoes_mcp'):
            self.assertEqual(r2[item]['criadas'], 0, item)
        self.assertEqual((r2['fitid']['copiadas'], r2['adiadas']['copiadas']), (0, 0))

    # -------------------------------------------------------------- switch-over
    def test_menus_antigos_invisiveis(self):
        visiveis = self.env['ir.ui.menu']._visible_menu_ids(debug=True)
        for xmlid in hooks.MENUS_ANTIGOS:
            menu = self.env.ref(xmlid, raise_if_not_found=False)
            if menu is None:
                continue
            self.assertFalse(menu.active, xmlid)
            self.assertNotIn(menu.id, visiveis, xmlid)

    def test_acoes_antigas_abrem_a_tela_nova(self):
        Acoes = self.env['ir.actions.actions']
        for xmlid in ('gz_financeiro_br.action_gz_extratos', 'gz_financeiro_br.action_gz_conciliacao',
                      'gz_financeiro_br.action_gz_cash_coding',
                      'gz_financeiro_br.action_gz_importar_ofx'):
            acao = Acoes._for_xml_id(xmlid)
            self.assertEqual((acao['type'], acao['tag']),
                             ('ir.actions.client', 'gz_conciliacao.conciliar'), xmlid)
        acao = Acoes._for_xml_id('gz_financeiro_br.action_gz_extrato_importado')
        self.assertEqual(acao['res_model'], 'gzc.importacao')
        # Unrelated window actions are untouched.
        self.assertEqual(Acoes._for_xml_id('account.action_account_journal_form')['res_model'],
                         'account.journal')

    def test_crons_antigos_desativados(self):
        self._rodar()
        for xmlid in ('gz_financeiro_br.cron_gz_marcar_resolucoes',
                      'gz_financeiro_br.cron_gz_reabrir_adiadas'):
            cron = self.env.ref(xmlid, raise_if_not_found=False)
            if cron:
                self.assertFalse(cron.active, xmlid)
        self.assertTrue(self.env.ref('gz_conciliacao.ir_cron_gzc_reabrir_adiadas').active)

    def test_noops_nao_fazem_nada(self):
        linha = self.criar_linha('A', -20.0, texto='TARIFA DOC').sudo()
        linha.write({'gz_sugestao_acao': 'conta', 'gz_sugestao_confianca': 99,
                     'gz_sugestao_account_id': self.despesa_a.id})
        self.assertEqual(linha.gz_sugestao_faixa, 'verde')
        alvo = (patch.object(type(self.env['ai.tool']), '_gz_arbitrar',
                             side_effect=AssertionError('old engine ran'), create=True)
                if 'ai.tool' in self.env else nullcontext())
        with alvo:
            self.assertTrue(linha.gz_calcular_sugestao())
        self.assertEqual((linha.gz_sugestao_acao, linha.gz_sugestao_confianca), ('conta', 99))
        resultado = linha.action_gz_aceitar_todas_verdes()
        self.assertEqual(resultado['tag'], 'gz_conciliacao.conciliar')
        self.assertFalse(linha.is_reconciled, "green accept must not reconcile anymore")
        sem_marca = self.conciliar_linha(self.criar_linha('A', 15.0, texto='X')).sudo()
        self.env['account.bank.statement.line']._cron_gz_marcar_resolucoes()
        self.assertFalse(sem_marca.gz_resolucao)

    def test_transferencia_da_linha_vai_para_aba_transferir(self):
        linha = self.l_fitid2.sudo()
        acao = linha._gz_abrir_transferencia()
        self.assertEqual(acao['tag'], 'gz_conciliacao.conciliar')
        self.assertEqual((acao['params']['statement_line_id'], acao['params']['aba']),
                         (linha.id, 'transferir'))
        wizard = self.env['gz.conciliar.wizard'].sudo().new({'line_id': linha.id})
        self.assertEqual(wizard.action_transferir()['params']['aba'], 'transferir')

    def test_painel_e_pendencias_leem_gzc_estado(self):
        self._rodar()
        empresas = [self.empresas['A'].id]
        Linha = self.env['account.bank.statement.line'].sudo()
        fila = Linha.search_count([('company_id', 'in', empresas),
                                   ('gzc_estado', 'in', ('pendente', 'aguardando_par'))])
        nao_conciliadas = Linha.search_count([('company_id', 'in', empresas),
                                              ('is_reconciled', '=', False)])
        self.assertLess(fila, nao_conciliadas, "the postponed line is not in the queue")
        self.assertEqual(self.env['gz.painel.financeiro']._gz_a_conciliar(empresas), fila)
        bloco = self.env['gz.pendencias.financeiro']._gz_extrato_pendente(
            empresas, fields.Date.today())
        self.assertEqual((bloco['quantidade'], bloco['acao']), (fila, 'gz_conciliacao.conciliar'))

    def test_relatorio_transferencias_a_revisar(self):
        conta_transito = self.dados['A']['default_account_assets']
        antiga = self.env['account.move'].sudo().create({
            'move_type': 'entry', 'journal_id': self.diario_a.id, 'date': '2026-09-10',
            'ref': 'Transferência GZC A → GZC B',
            'line_ids': [
                (0, 0, {'name': 'x', 'account_id': conta_transito.id, 'debit': 300.0}),
                (0, 0, {'name': 'x', 'account_id': self.diario_a.default_account_id.id,
                        'credit': 300.0}),
            ],
        })
        linha = self.criar_linha('A', -300.0, texto='TED GZC B').sudo()
        _liq, suspensa, _o = linha._seek_for_lines()
        cr = self.env.cr
        cr.execute(SQL("UPDATE account_move SET state = 'draft' WHERE id = %s", linha.move_id.id))
        cr.execute(SQL("UPDATE account_move_line SET account_id = %s WHERE id = %s",
                       self.diario_a.default_account_id.id, suspensa.id))
        self.env.invalidate_all()
        normal = self.criar_linha('A', -1.0, texto='NORMAL')
        Rev = self.env['gzc.revisar.transferencia']
        achados = Rev.search([('company_id', '=', self.empresas['A'].id)])
        por_move = {r.move_id: r for r in achados}
        self.assertEqual(por_move[antiga].tipo, 'transferencia_antiga')
        self.assertEqual(por_move[linha.move_id].tipo, 'extrato_rascunho')
        self.assertEqual(por_move[linha.move_id].linhas_banco, 2)
        self.assertNotIn(normal.move_id, por_move)
        self.assertEqual(antiga.state, 'draft', "the report never changes the entries")
