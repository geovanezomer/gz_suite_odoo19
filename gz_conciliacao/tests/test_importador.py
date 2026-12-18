# -*- coding: utf-8 -*-
"""Importador ORM (T7): ``services/importador.py``.

Cobre D9 inteiro com o banco: sha256 recusado, FITID, chave composta por
contagem, um ``account.bank.statement`` por arquivo com LEDGERBAL e
anexo, ``is_complete``/lacuna, forçar transação, ``gzc_possivel_duplicata``,
CSV com erro (V4), desfazer, idempotência e multiempresa.
"""
import json
import os
import uuid
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.importacao import dedupe
from odoo.addons.gz_conciliacao.motor import normalizar as motor_normalizar
from odoo.addons.gz_conciliacao.services import aplicador, importador

from .common_gzc import GzcCommon

ARQUIVOS = os.path.join(os.path.dirname(__file__), 'arquivos')
CONTA_SANTANDER = '01234567-8'      # ACCTID do arquivo: 0001012345678


def _ler(nome):
    with open(os.path.join(ARQUIVOS, nome), 'rb') as f:
        return f.read()


def gerar_ofx(transacoes, dtstart, dtend, ledger=None, acctid='0001012345678'):
    """OFX 1.02 SGML mínimo. ``transacoes`` = [(AAAAMMDD, valor_str, memo, fitid)]."""
    blocos = ''.join(
        '<STMTTRN>\n<TRNTYPE>%s\n<DTPOSTED>%s\n<TRNAMT>%s\n<FITID>%s\n<MEMO>%s\n</STMTTRN>\n'
        % ('CREDIT' if not v.startswith('-') else 'DEBIT', d, v, f, m)
        for d, v, m, f in transacoes)
    saldo = ('<LEDGERBAL>\n<BALAMT>%s\n<DTASOF>%s\n</LEDGERBAL>\n' % (ledger, dtend)
             if ledger is not None else '')
    return ('OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\nCHARSET:1252\n\n<OFX>\n<BANKMSGSRSV1>\n'
            '<STMTTRNRS>\n<STMTRS>\n<CURDEF>BRL\n<BANKACCTFROM>\n<BANKID>033\n<ACCTID>%s\n'
            '<ACCTTYPE>CHECKING\n</BANKACCTFROM>\n<BANKTRANLIST>\n<DTSTART>%s\n<DTEND>%s\n%s'
            '</BANKTRANLIST>\n%s</STMTRS>\n</STMTTRNRS>\n</BANKMSGSRSV1>\n</OFX>\n'
            % (acctid, dtstart, dtend, blocos, saldo)).encode('ascii')


@tagged('post_install', '-at_install')
class TestImportador(GzcCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.journal = cls.dados['A']['default_journal_bank']
        cls.journal.bank_acc_number = CONTA_SANTANDER
        cls.journal_b = cls.dados['B']['default_journal_bank']
        cls.operador = cls.criar_usuario('gzc_t7_op', 'gz_conciliacao.group_gzc_operador')

    # ------------------------------------------------------------ helpers
    def previa(self, conteudo, nome='extrato.ofx', journal=None, env=None, mapeamento=None):
        resultado = importador.previa(env or self.env, journal or self.journal, nome, conteudo,
                                      mapeamento)
        json.dumps(resultado)        # contrato: JSON serializável (T10/T12)
        return resultado

    def importar(self, conteudo, nome='extrato.ofx', journal=None, env=None, forcar=(),
                 ignorar=False):
        p = self.previa(conteudo, nome, journal, env)
        self.assertTrue(p['token'], p['erros'])
        r = importador.importar(env or self.env, p['token'], forcar, str(uuid.uuid4()),
                                ignorar_linhas_com_erro=ignorar)
        json.dumps(r)
        return p, r

    def importacao(self, r):
        return self.env['gzc.importacao'].browse(r['importacao_id'])

    # ------------------------------------------------------- sha256 / 2×
    def test_importar_duas_vezes(self):
        conteudo = _ler('santander_20260911_0709.ofx')
        p, r = self.importar(conteudo)
        self.assertEqual(p['n'], {'arquivo': 13, 'novas': 13, 'dup_fitid': 0, 'dup_chave': 0,
                                  'erros': 0})
        self.assertIs(p['conta_confere'], True)
        self.assertIsNone(p['lacuna'])
        self.assertIs(p['saldo_confere'], True)
        imp = self.importacao(r)
        stmt = imp.statement_id
        self.assertEqual(len(stmt.line_ids), 13)
        self.assertEqual(stmt.line_ids, imp.linha_ids)
        self.assertAlmostEqual(stmt.balance_end_real, 11363.06)
        # Diário sem histórico: abertura vem do arquivo (LEDGERBAL − Σ).
        self.assertAlmostEqual(stmt.balance_start, 10000.00)
        self.assertTrue(stmt.is_complete)
        self.assertTrue(r['is_complete'])
        self.assertIs(r['saldo_confere'], True)
        self.assertEqual(len(stmt.attachment_ids), 1)
        self.assertEqual(stmt.attachment_ids.raw, conteudo)
        self.assertEqual(imp.attachment_id.raw, conteudo)
        self.assertEqual(imp.attachment_id.res_id, imp.id)
        self.assertTrue(all(stmt.line_ids.mapped('gzc_fitid')))
        self.assertEqual(imp.sha256, dedupe.sha256_arquivo(conteudo))

        # Mesmo arquivo de novo: recusado pelo sha256, sem token.
        p2 = self.previa(conteudo)
        self.assertFalse(p2['token'])
        self.assertFalse(p2['pode_importar'])
        self.assertEqual(p2['ja_importado']['importacao_id'], imp.id)
        self.assertIn('already_imported', [e['codigo'] for e in p2['erros']])

        # Mesmo conteúdo com um byte a mais (sha diferente): 0 novas pelo FITID.
        p3 = self.previa(conteudo + b'\n')
        self.assertTrue(p3['token'])
        self.assertEqual(p3['n']['novas'], 0)
        self.assertEqual(p3['n']['dup_fitid'], 13)
        r3 = importador.importar(self.env, p3['token'], [], 'k3')
        self.assertEqual(r3['n_novas'], 0)
        self.assertFalse(r3['statement_id'])
        self.assertEqual(len(self.journal.env['account.bank.statement.line'].search(
            [('journal_id', '=', self.journal.id)])), 13)

    def test_idempotencia_mesma_chave(self):
        conteudo = _ler('santander_20260911_0709.ofx')
        p = self.previa(conteudo)
        r1 = importador.importar(self.env, p['token'], [], 'chave-1')
        r2 = importador.importar(self.env, p['token'], [], 'chave-1')
        self.assertFalse(r1['repetida'])
        self.assertTrue(r2['repetida'])
        self.assertEqual(r1['importacao_id'], r2['importacao_id'])
        self.assertEqual(r1['statement_id'], r2['statement_id'])
        self.assertEqual(self.env['gzc.importacao'].search_count(
            [('journal_id', '=', self.journal.id)]), 1)
        # Outra chave com o mesmo token = segunda importação do mesmo arquivo.
        with self.assertRaises(UserError):
            importador.importar(self.env, p['token'], [], 'chave-2')

    # --------------------------------------------- reexportação Santander
    def test_reexportacao_santander_zero_novas(self):
        """Caso de 11/09/2026: FITIDs mudam a cada exportação; chave por contagem segura."""
        self.importar(_ler('santander_20260911_1112.ofx'))
        p = self.previa(_ler('santander_20260911_0709.ofx'))
        self.assertEqual(p['n']['novas'], 0)
        self.assertEqual(p['n']['dup_fitid'], 0)
        self.assertEqual(p['n']['dup_chave'], 13)
        self.assertTrue(all(d['linha_existente'] for d in p['duplicadas']))
        r = importador.importar(self.env, p['token'], [], 'k')
        self.assertEqual(r['n_novas'], 0)
        self.assertEqual(self.env['account.bank.statement.line'].search_count(
            [('journal_id', '=', self.journal.id)]), 14)

    def test_reexportacao_santander_so_a_nova_e_saldo_completo(self):
        _p1, r1 = self.importar(_ler('santander_20260911_0709.ofx'))
        stmt1 = self.importacao(r1).statement_id
        p2, r2 = self.importar(_ler('santander_20260911_1112.ofx'))
        self.assertEqual((p2['n']['novas'], p2['n']['dup_chave']), (1, 13))
        self.assertIsNone(p2['lacuna'])
        stmt2 = self.importacao(r2).statement_id
        self.assertEqual(len(stmt2.line_ids), 1)
        # Saldo inicial do novo = saldo final do anterior → completo e válido.
        self.assertEqual(stmt2.balance_start, stmt1.balance_end_real)
        self.assertAlmostEqual(stmt2.balance_end_real, 10723.06)
        self.assertEqual(p2['saldo_confere'], stmt2.is_complete)
        self.assertTrue(stmt2.is_complete)
        self.assertTrue(stmt2.is_valid)

    # ------------------------------------------------------ is_complete
    def test_saldo_nao_confere_is_complete_falso(self):
        self.importar(_ler('santander_20260911_0709.ofx'))           # fecha 11.363,06 em 10/09
        conteudo = gerar_ofx([('20260911', '-100.00', 'TARIFA', 'X1')],
                             '20260911', '20260911', ledger='99999.99')
        p, r = self.importar(conteudo)
        self.assertIs(p['saldo_confere'], False)
        self.assertAlmostEqual(p['saldo_final_previsto'], 11263.06)
        self.assertIn('balance_mismatch', [a['codigo'] for a in p['avisos']])
        stmt = self.importacao(r).statement_id
        self.assertAlmostEqual(stmt.balance_start, 11363.06)
        self.assertFalse(stmt.is_complete)
        self.assertIs(r['saldo_confere'], False)

    def test_lacuna_detectada(self):
        self.importar(_ler('santander_20260911_0709.ofx'))           # DTEND 10/09
        conteudo = gerar_ofx([('20260921', '-10.00', 'TARIFA', 'G1')],
                             '20260920', '20260925', ledger='11353.06')
        p = self.previa(conteudo)
        self.assertEqual(p['lacuna']['de'], '2026-09-11')
        self.assertEqual(p['lacuna']['ate'], '2026-09-19')
        self.assertEqual(p['lacuna']['dias'], 9)
        self.assertTrue(p['lacuna']['ultimo_extrato']['statement_id'])
        self.assertIn('gap', [a['codigo'] for a in p['avisos']])
        # Arquivo contíguo (começa no dia seguinte) não é lacuna.
        contiguo = gerar_ofx([('20260911', '-10.00', 'TARIFA', 'G2')], '20260911', '20260911')
        self.assertIsNone(self.previa(contiguo)['lacuna'])

    # -------------------------------------------------------------- CSV
    def test_csv_debito_credito_separados(self):
        conteudo = _ler('generico_debito_credito.csv')
        p, r = self.importar(conteudo, nome='extrato.csv')
        self.assertEqual(p['arquivo']['formato'], 'csv')
        self.assertEqual(p['n']['novas'], 3)
        linhas = self.importacao(r).linha_ids.sorted('date')
        self.assertEqual(linhas.mapped('amount'), [1500.00, -320.45, -45.00])
        self.assertEqual(linhas[0].ref, '123')
        self.assertIsNone(r['saldo_confere'])             # CSV não traz saldo
        self.assertEqual(self.journal.gzc_csv_mapeamento['debito'], 'Débito')
        self.assertEqual(self.journal.gzc_csv_mapeamento['credito'], 'Crédito')

    def test_csv_com_erros_bloqueia_salvo_confirmacao(self):
        conteudo = ('Data;Histórico;Valor\n10/09/2026;PIX A;10,00\n'
                    '99/99/2026;QUEBRADA;5,00\n11/09/2026;PIX B;-3,50\n').encode('utf-8')
        p = self.previa(conteudo, nome='x.csv')
        self.assertTrue(p['exige_confirmacao_erros'])
        self.assertEqual(p['n']['erros'], 1)
        self.assertEqual(p['erros_linhas'][0]['codigo'], 'csv_invalid_date')
        self.assertEqual(p['erros_linhas'][0]['linha'], 3)
        with self.assertRaises(UserError):
            importador.importar(self.env, p['token'], [], 'k1')
        r = importador.importar(self.env, p['token'], [], 'k2', ignorar_linhas_com_erro=True)
        imp = self.importacao(r)
        self.assertEqual(imp.n_novas, 2)
        self.assertEqual(imp.n_ignoradas, 1)
        aviso = next(a for a in imp.avisos_json if a['codigo'] == 'rows_skipped')
        self.assertEqual(aviso['linhas'][0]['linha'], 3)

    def test_csv_erro_de_arquivo_vem_traduzivel_sem_token(self):
        p = self.previa(b'   \n', nome='vazio.csv')
        self.assertFalse(p['token'])
        self.assertEqual(p['erros'][0]['codigo'], 'csv_empty')
        self.assertTrue(p['erros'][0]['mensagem'])

    # ---------------------------------------------------- multiconjunto
    def test_dois_pix_iguais_um_na_base(self):
        self.criar_linha('A', 50.0, '2026-09-10', 'PIX RECEBIDO JOAO')
        conteudo = ('Data;Histórico;Valor\n10/09/2026;PIX RECEBIDO JOAO;50,00\n'
                    '10/09/2026;Pix Recebido  Joao;50,00\n').encode('utf-8')
        p, r = self.importar(conteudo, nome='pix.csv')
        self.assertEqual((p['n']['novas'], p['n']['dup_chave']), (1, 1))
        linha = self.importacao(r).linha_ids
        self.assertEqual(len(linha), 1)
        self.assertFalse(linha.gzc_possivel_duplicata)    # mesmo texto normalizado
        self.assertEqual(self.env['account.bank.statement.line'].search_count(
            [('journal_id', '=', self.journal.id), ('date', '=', '2026-09-10')]), 2)

    def test_possivel_duplicata_texto_diferente(self):
        self.criar_linha('A', 50.0, '2026-09-10', 'PIX RECEBIDO JOAO')
        conteudo = ('Data;Histórico;Valor\n10/09/2026;PIX RECEBIDO JOAO;50,00\n'
                    '10/09/2026;PIX RECEBIDO MARIA;50,00\n').encode('utf-8')
        p, r = self.importar(conteudo, nome='pix.csv')
        self.assertTrue(p['novas'][0]['possivel_duplicata'])
        linha = self.importacao(r).linha_ids
        self.assertEqual(linha.payment_ref, 'PIX RECEBIDO MARIA')
        self.assertTrue(linha.gzc_possivel_duplicata)

    def test_forcar_duplicata_por_chave_registrada(self):
        existente = self.criar_linha('A', 50.0, '2026-09-10', 'PIX RECEBIDO JOAO')
        conteudo = 'Data;Histórico;Valor\n10/09/2026;PIX RECEBIDO JOAO;50,00\n'.encode('utf-8')
        p = self.previa(conteudo, nome='f.csv')
        self.assertEqual(p['n']['dup_chave'], 1)
        dup = p['duplicadas'][0]
        self.assertTrue(dup['pode_forcar'])
        self.assertEqual(dup['linha_existente']['id'], existente.id)
        r = importador.importar(self.env, p['token'], [dup['indice']], 'k')
        imp = self.importacao(r)
        self.assertEqual((imp.n_novas, imp.n_forcadas, imp.n_dup_chave), (1, 1, 0))
        self.assertEqual(imp.forcadas_json[0]['indice'], dup['indice'])
        self.assertEqual(imp.forcadas_json[0]['linha_existente']['id'], existente.id)
        self.assertEqual(imp.forcadas_json[0]['usuario_id'], self.env.uid)
        self.assertTrue(imp.linha_ids.gzc_possivel_duplicata)

    def test_forcar_duplicata_por_fitid_recusado(self):
        self.importar(_ler('santander_20260911_0709.ofx'))
        p = self.previa(_ler('santander_20260911_0709.ofx') + b'\n')
        with self.assertRaises(UserError):
            importador.importar(self.env, p['token'], [p['duplicadas'][0]['indice']], 'k')

    # ---------------------------------------------------------- conta
    def test_conta_divergente_avisa_sem_bloquear(self):
        self.journal.bank_account_id = self.env['res.partner.bank'].create({
            'acc_number': '99999-1', 'partner_id': self.journal.company_id.partner_id.id})
        p, r = self.importar(_ler('santander_20260911_0709.ofx'))
        self.assertIs(p['conta_confere'], False)
        self.assertIn('account_mismatch', [a['codigo'] for a in p['avisos']])
        self.assertEqual(r['n_novas'], 13)
        self.assertIn('account_mismatch', [a['codigo'] for a in self.importacao(r).avisos_json])

    def test_conta_confere_por_sufixo(self):
        self.assertIs(importador.conta_confere('0001012345678', '01234567-8'), True)
        self.assertIs(importador.conta_confere('0001012345678', '8'), False)
        self.assertIs(importador.conta_confere('0001012345678', '9999012345678'), False)
        self.assertIsNone(importador.conta_confere('', '01234567-8'))

    # -------------------------------------------------------- desfazer
    def test_desfazer_com_linha_conciliada_recusado(self):
        _p, r = self.importar(_ler('santander_20260911_0709.ofx'))
        imp = self.importacao(r)
        self.conciliar_linha(imp.linha_ids[0])
        with self.assertRaises(UserError):
            importador.desfazer(self.env, imp, 'k')
        self.assertEqual(imp.estado, 'importada')
        self.assertEqual(len(imp.linha_ids), 13)

    def test_gestor_desfaz_importacao_com_linha_conciliada_e_desfeita(self):
        """Owner's decision 15/12: a Manager undoes the import; the trail keeps a copy of the
        line. An Operator is refused, without being sent to an administrator."""
        _p, r = self.importar(_ler('santander_20260911_0709.ofx'))
        imp = self.importacao(r)
        linha = imp.linha_ids[0]
        conta = self.dados['A']['default_account_expense']
        aplicador.aplicar(self.env, linha, {'acao': 'lancar', 'rateio': [
            {'account_id': conta.id, 'valor': abs(linha.amount)}]}, 'k-aplicar')
        aplicador.desfazer(self.env, linha, 'diario errado', 'k-desfazer-linha')
        data, historico, valor = linha.date, linha.payment_ref, linha.amount
        decisoes = self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)])
        self.assertEqual(len(decisoes), 2)
        env_op = self.env(user=self.operador)
        with self.assertRaisesRegex(UserError, 'Only a Reconciliation Manager') as erro:
            importador.desfazer(env_op, env_op['gzc.importacao'].browse(imp.id), 'k-op')
        self.assertNotIn('administrator', str(erro.exception))
        res = importador.desfazer(self.env, imp, 'k-gestor')
        self.assertTrue(res['ok'])
        self.assertEqual(imp.estado, 'desfeita')
        self.assertFalse(linha.exists())
        decisoes.invalidate_recordset()
        self.assertEqual(len(decisoes.exists()), 2, "the trail survives")
        for decisao in decisoes:
            self.assertFalse(decisao.statement_line_id)
            self.assertEqual(decisao.linha_data, data)
            self.assertEqual(decisao.linha_historico, historico)
            self.assertAlmostEqual(decisao.valor, valor, 2)

    def test_desfazer_e_reimportar_mesmo_arquivo(self):
        conteudo = _ler('santander_20260911_0709.ofx')
        _p, r = self.importar(conteudo)
        imp = self.importacao(r)
        stmt = imp.statement_id
        res = importador.desfazer(self.env, imp, 'k-desfazer')
        self.assertTrue(res['ok'])
        self.assertEqual(res['n_apagadas'], 13)
        self.assertEqual(imp.estado, 'desfeita')
        self.assertFalse(stmt.exists())
        self.assertFalse(self.env['account.bank.statement.line'].search(
            [('journal_id', '=', self.journal.id)]))
        self.assertTrue(imp.attachment_id.exists())   # trilha mantém o arquivo
        self.assertTrue(importador.desfazer(self.env, imp, 'k-desfazer')['repetida'])
        # Mesmo arquivo de novo, na MESMA transação (índice parcial + flush).
        _p2, r2 = self.importar(conteudo)
        self.assertEqual(r2['n_novas'], 13)
        self.assertNotEqual(r2['importacao_id'], imp.id)

    # ---------------------------------------------------- multiempresa
    def test_multiempresa_diario_de_outra_empresa(self):
        conteudo = _ler('santander_20260911_0709.ofx')
        env_op = self.env(user=self.operador)
        with self.assertRaises(AccessError):
            importador.previa(env_op, self.journal_b.id, 'x.ofx', conteudo)
        # Usuário com A e B, mas só A marcada no seletor: também recusa.
        op_ab = self.criar_usuario('gzc_t7_ab', 'gz_conciliacao.group_gzc_operador', ('A', 'B'))
        env_ab = self.env(user=op_ab, context={'allowed_company_ids': [self.empresas['A'].id]})
        with self.assertRaises(AccessError):
            importador.previa(env_ab, self.journal_b.id, 'x.ofx', conteudo)

    def test_operador_importa_e_desfaz_sem_sudo(self):
        env_op = self.env(user=self.operador)
        _p, r = self.importar(_ler('santander_20260911_0709.ofx'), env=env_op)
        imp = env_op['gzc.importacao'].browse(r['importacao_id'])
        self.assertEqual(imp.user_id, self.operador)
        self.assertEqual(len(imp.statement_id.line_ids), 13)
        self.assertTrue(importador.desfazer(env_op, imp, 'k')['ok'])

    def test_token_de_outro_usuario_nao_serve(self):
        p = self.previa(_ler('santander_20260911_0709.ofx'))
        with self.assertRaises(AccessError):
            importador.importar(self.env(user=self.operador), p['token'], [], 'k')

    def test_sem_grupo_operador(self):
        sem = self.criar_usuario('gzc_t7_sem', 'account.group_account_invoice')
        with self.assertRaises(AccessError):
            importador.previa(self.env(user=sem), self.journal.id, 'x.ofx',
                              _ler('santander_20260911_0709.ofx'))

    # ----------------------------------------------------- token / cron
    def test_token_vencido(self):
        p = self.previa(_ler('santander_20260911_0709.ofx'))
        agora = fields.Datetime.now() + importador.VALIDADE_TOKEN + timedelta(minutes=1)
        with patch.object(fields.Datetime, 'now', return_value=agora):
            with self.assertRaises(UserError):
                importador.importar(self.env, p['token'], [], 'k')

    def test_cron_apaga_temporarios_vencidos(self):
        vencido = self.previa(_ler('santander_20260911_0709.ofx'))
        valido = self.previa(_ler('santander_20260911_1112.ofx'))
        id_vencido = int(vencido['token'].split(':')[0])
        id_valido = int(valido['token'].split(':')[0])
        self.env.flush_all()
        self.env.cr.execute("UPDATE ir_attachment SET create_date = now() - interval '2 hours' "
                            "WHERE id = %s", (id_vencido,))
        self.env.invalidate_all()
        n = self.env['gzc.importacao']._cron_gzc_limpar_temporarios()
        self.assertEqual(n, 1)
        Anexo = self.env['ir.attachment'].sudo()
        self.assertFalse(Anexo.browse(id_vencido).exists())
        self.assertTrue(Anexo.browse(id_valido).exists())
        self.assertTrue(self.env.ref('gz_conciliacao.ir_cron_gzc_limpar_importacoes_temporarias'))

    def test_dispara_cron_de_sugestoes_quando_existe(self):
        cron = self.env.ref(importador.XMLID_CRON_SUGERIR, raise_if_not_found=False)
        if not cron:
            cron = self.env['ir.cron'].sudo().create({
                'name': 'gzc teste sugerir', 'model_id': self.env.ref('base.model_res_partner').id,
                'state': 'code', 'code': 'model.browse()', 'interval_number': 1,
                'interval_type': 'hours'})
            modulo, nome = importador.XMLID_CRON_SUGERIR.split('.')
            self.env['ir.model.data'].sudo().create({
                'module': modulo, 'name': nome, 'model': 'ir.cron', 'res_id': cron.id})
            self.env.registry.clear_cache()
        antes = self.env['ir.cron.trigger'].sudo().search_count([('cron_id', '=', cron.id)])
        _p, r = self.importar(_ler('santander_20260911_0709.ofx'))
        self.assertTrue(r['cron_disparado'])
        self.assertEqual(self.env['ir.cron.trigger'].sudo().search_count(
            [('cron_id', '=', cron.id)]), antes + 1)

    def test_sem_cron_de_sugestoes_nao_falha(self):
        with patch.object(importador, 'XMLID_CRON_SUGERIR', 'gz_conciliacao.nao_existe_t7'):
            _p, r = self.importar(_ler('santander_20260911_0709.ofx'))
        self.assertFalse(r['cron_disparado'])

    # ------------------------------------------ V4: normalização equivalente
    def test_normalizar_historico_equivale_ao_motor(self):
        amostras = [
            'PIX ENVIADO     ORTHOPHYSIO', 'Pix Enviado Orthophysio', 'Clínica São José Ltda.',
            'TED 033.0001 - FULANO DE TAL', 'PAGTO BOLETO  Nº 123/456', 'Tarifa Pacote Serviços',
            'ÁÉÍÓÚ àèìòù âêîôû ãõ ç ÇÑñ', 'pix\trecebido\njoão', '  ', '', None, False,
            'Ⅻ ﬁ ½ ² CNPJ 12.345.678/0001-95', 'ª º °', 'DÉB. AUT. ÁGUA/ESGOTO',
            'CRÉD.PIX*MARIA-JOSÉ', 'R$ 1.234,56', 'émoji 🙂 ok',
        ]
        for texto in amostras:
            with self.subTest(texto=texto):
                self.assertEqual(dedupe.normalizar_historico(texto),
                                 motor_normalizar.normalizar(texto))
