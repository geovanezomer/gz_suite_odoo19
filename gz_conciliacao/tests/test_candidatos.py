# -*- coding: utf-8 -*-
"""T9 — snapshot and candidate set (decisao_admin §3.1, §3.2; defect D-6)."""
import ast
import logging
from datetime import date
from pathlib import Path
from unittest.mock import patch

from odoo import Command
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import candidatos as svc_candidatos
from odoo.addons.gz_conciliacao.services import contexto as svc_contexto
from odoo.addons.gz_conciliacao.services import snapshot as svc_snapshot
from odoo.addons.gz_conciliacao.services import sugestoes as svc_sugestoes
from odoo.addons.gz_conciliacao.motor.tipos import Candidato, LinhaExtrato

from .common_gzc import GzcCommon

_logger = logging.getLogger(__name__)

#: Valid CNPJ (check digits) used as the shared partner's VAT.
CNPJ = '11.222.333/0001-81'
CNPJ_LIMPO = '11222333000181'
DIA = date(2026, 9, 10)


class CenarioT9(GzcCommon):
    """Five companies; one partner shared by all of them (company_id empty), as in Convsul."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.parceiro = cls.env['res.partner'].create({
            'name': 'Zeta Ortodontia', 'vat': CNPJ, 'company_id': False})
        cls.StLine = cls.env['account.bank.statement.line']

    @classmethod
    def titulo(cls, sigla, valor, tipo='out_invoice', data=DIA, vencimento=None,
               parceiro=None, post=True):
        dados = cls.dados[sigla]
        diario = dados['default_journal_sale' if tipo.startswith('out') else 'default_journal_purchase']
        move = cls.env['account.move'].with_company(dados['company']).create({
            'move_type': tipo,
            'partner_id': (parceiro or cls.parceiro).id,
            'invoice_date': data,
            'invoice_date_due': vencimento or data,
            'journal_id': diario.id,
            'invoice_line_ids': [Command.create({
                'name': 'Servico', 'quantity': 1, 'price_unit': valor, 'tax_ids': []})],
        })
        if post:
            move.action_post()
        return move.line_ids.filtered(
            lambda l: l.account_id.account_type in ('asset_receivable', 'liability_payable'))

    def env_usuario_multi(self, atual='A'):
        """Operator with companies A and C, both selected (``atual`` first)."""
        usuario = self.criar_usuario(
            'gzc_t9_multi_%s' % atual.lower(), 'gz_conciliacao.group_gzc_operador',
            siglas=('A', 'C'))
        outra = 'C' if atual == 'A' else 'A'
        return self.env(user=usuario, context=dict(
            self.env.context,
            allowed_company_ids=[self.empresas[atual].id, self.empresas[outra].id]))

    @staticmethod
    def carregar(env, linhas):
        registros, snap = svc_snapshot.de_registros(linhas.with_env(env))
        configs = {cid: svc_contexto.config_empresa(env['res.company'].browse(cid),
                                                    com_historico=False)
                   for cid in {linha.company_id for linha in snap}}
        return registros, snap, svc_candidatos.carregar(registros, snap, configs)


@tagged('post_install', '-at_install', 'gzc_t9')
class TestSnapshot(CenarioT9):

    def test_converte_linha_com_estado_l0(self):
        linha = self.criar_linha('A', valor=-1181.25, data='2026-09-05',
                                 texto='PIX ENVIADO %s TRUXTON' % CNPJ,
                                 partner_id=self.parceiro.id, gzc_fitid='F1',
                                 gzc_possivel_duplicata=True,
                                 gzc_adiada_ate='2026-10-01',
                                 narration='<p>nota <strong>interna</strong></p>',
                                 transaction_details={'b': 'SEGUNDO', 'a': 'PRIMEIRO'})
        _registros, (snap,) = svc_snapshot.de_registros(linha)
        self.assertIsInstance(snap, LinhaExtrato)
        self.assertEqual(snap.valor, -118125)
        self.assertEqual(snap.data, date(2026, 9, 5))
        self.assertEqual(snap.company_id, self.empresas['A'].id)
        self.assertEqual(snap.partner_id, self.parceiro.id)
        self.assertEqual(snap.fitid, 'F1')
        self.assertIn(CNPJ_LIMPO, snap.documentos)
        # narration as plain text (no HTML tag becomes a token), details sorted by key.
        self.assertEqual(snap.texto_bruto, 'PRIMEIRO SEGUNDO nota *interna*')
        self.assertNotIn('STRONG', snap.tokens)
        self.assertTrue(snap.possivel_duplicata)
        self.assertEqual(snap.duplicata_de, snap.data)
        self.assertEqual(snap.adiada_ate, date(2026, 10, 1))
        self.assertFalse(snap.conciliada)
        self.assertFalse(snap.moeda_estrangeira)
        self.assertFalse(snap.periodo_bloqueado)

    def test_conciliada_bloqueada_e_moeda_estrangeira(self):
        # The core refuses a lock date over unreconciled lines: reconcile first, then lock.
        bloqueada = self.conciliar_linha(self.criar_linha('A', valor=60.0, data='2026-08-31'))
        self.empresas['A'].sudo().fiscalyear_lock_date = date(2026, 8, 31)
        aberta = self.criar_linha('A', valor=70.0, data='2026-09-01')
        eur = self.setup_other_currency('EUR')
        estrangeira = self.criar_linha('A', valor=80.0, foreign_currency_id=eur.id,
                                       amount_currency=16.0)
        _r, snaps = svc_snapshot.de_registros(bloqueada | aberta | estrangeira)
        por_id = {s.id: s for s in snaps}
        self.assertTrue(por_id[bloqueada.id].conciliada)
        self.assertTrue(por_id[bloqueada.id].periodo_bloqueado)
        self.assertEqual(svc_snapshot.data_bloqueio(self.empresas['A']), date(2026, 8, 31))
        self.assertFalse(por_id[aberta.id].periodo_bloqueado)
        self.assertFalse(por_id[aberta.id].conciliada)
        self.assertTrue(por_id[estrangeira.id].moeda_estrangeira)
        self.assertFalse(por_id[aberta.id].moeda_estrangeira)

    def test_ordem_por_data_e_id_e_um_search(self):
        l3 = self.criar_linha('A', valor=3.0, data='2026-09-12')
        l1 = self.criar_linha('A', valor=1.0, data='2026-09-01')
        l2 = self.criar_linha('A', valor=2.0, data='2026-09-12')
        self.env.invalidate_all()
        with patch.object(type(self.StLine), 'search_fetch', autospec=True,
                          side_effect=type(self.StLine).search_fetch) as espiao:
            registros, snaps = svc_snapshot.de_registros(l3 | l2 | l1)
        self.assertEqual(espiao.call_count, 1)
        self.assertEqual([s.id for s in snaps], [l1.id, l3.id, l2.id] if l3.id < l2.id
                         else [l1.id, l2.id, l3.id])
        self.assertEqual(registros.ids, [s.id for s in snaps])


@tagged('post_install', '-at_install', 'gzc_t9')
class TestCandidatos(CenarioT9):

    def test_dominio_do_nucleo_uma_vez_por_empresa(self):
        linhas = self.StLine
        for i in range(3):
            linhas |= self.criar_linha('A', valor=100.0 + i)
        for i in range(2):
            linhas |= self.criar_linha('B', valor=200.0 + i)
        original = type(self.StLine)._get_default_amls_matching_domain
        with patch.object(type(self.StLine), '_get_default_amls_matching_domain',
                          autospec=True, side_effect=original) as espiao:
            _r, _s, resultado = self.carregar(self.env, linhas)
        self.assertEqual(espiao.call_count, 2)
        self.assertEqual(sorted(resultado), sorted([self.empresas['A'].id, self.empresas['B'].id]))

    def test_filtros_janela_residual_lote_e_ordem(self):
        dentro = self.titulo('A', 300.0, vencimento=date(2026, 9, 20))
        cedo = self.titulo('A', 300.0, data=date(2026, 5, 1), vencimento=date(2026, 5, 1))
        tarde = self.titulo('A', 300.0, vencimento=date(2026, 10, 30))
        rascunho = self.titulo('A', 300.0, post=False)
        pago = self.titulo('A', 300.0)
        conciliada = self.criar_linha('A', valor=300.0, texto='pagamento')
        self.conciliar_linha(conciliada, pago.account_id)
        conciliada.flush_recordset()
        # Pay ``pago`` fully with the statement line through the core reconcile.
        _liq, _susp, contrapartes = conciliada.sudo()._seek_for_lines()
        (contrapartes | pago).filtered(lambda l: l.account_id == pago.account_id).reconcile()
        fornecedor = self.titulo('A', 450.0, tipo='in_invoice', vencimento=date(2026, 9, 5))
        linha = self.criar_linha('A', valor=300.0, data='2026-09-10')
        _r, _s, resultado = self.carregar(self.env, linha)
        dados = resultado[self.empresas['A'].id]
        ids = [c.aml_id for c in dados.candidatos]
        self.assertIn(dentro.id, ids)
        self.assertIn(fornecedor.id, ids)
        for fora in (cedo, tarde, rascunho, pago):
            self.assertNotIn(fora.id, ids)
        # The batch line's own suspense item is never a candidate.
        self.assertFalse(set(ids) & set(linha.move_id.line_ids.ids))
        self.assertTrue(all(c.residual != 0 for c in dados.candidatos))
        # Ordered by (due date, id).
        chaves = [(c.vencimento or c.data, c.aml_id) for c in dados.candidatos]
        self.assertEqual(chaves, sorted(chaves))
        cand = next(c for c in dados.candidatos if c.aml_id == dentro.id)
        self.assertIsInstance(cand, Candidato)
        self.assertEqual((cand.tipo, cand.residual, cand.partner_vat, cand.vencimento),
                         ('titulo', 30000, CNPJ_LIMPO, date(2026, 9, 20)))
        self.assertEqual(cand.nome_move, dentro.move_id.name)
        forn = next(c for c in dados.candidatos if c.aml_id == fornecedor.id)
        self.assertEqual(forn.residual, -45000)

    def test_indices(self):
        a = self.titulo('A', 120.0)
        b = self.titulo('A', 120.0, tipo='in_invoice')
        outro = self.env['res.partner'].create({'name': 'Outro', 'vat': '11.222.333/0002-62'})
        c = self.titulo('A', 99.0, parceiro=outro)
        entrada = self.criar_linha('A', valor=120.0)
        _r, (snap,), resultado = self.carregar(self.env, entrada)
        indice = resultado[self.empresas['A'].id].indice
        self.assertEqual([x.aml_id for x in indice.do_valor(snap)], [a.id])
        self.assertEqual({x.aml_id for x in indice.por_centavos[12000]}, {a.id, b.id})
        self.assertEqual([x.aml_id for x in indice.do_parceiro(snap, self.parceiro.id)], [a.id])
        self.assertEqual({x.aml_id for x in indice.por_raiz['11222333']}, {a.id, b.id, c.id})
        self.assertEqual([x.aml_id for x in indice.do_valor(snap, tolerancia=2100)], [a.id, c.id]
                         if (c.date_maturity, c.id) > (a.date_maturity, a.id) else [c.id, a.id])

    def test_ordem_deterministica(self):
        for valor in (10.0, 10.0, 20.0, 30.0):
            self.titulo('A', valor)
        linhas = self.criar_linha('A', valor=10.0) | self.criar_linha('A', valor=20.0)
        _r, _s, r1 = self.carregar(self.env, linhas)
        self.env.invalidate_all()
        _r, _s, r2 = self.carregar(self.env, linhas)
        cid = self.empresas['A'].id
        self.assertEqual(r1[cid].candidatos, r2[cid].candidatos)

    def test_teto_de_seguranca(self):
        self.titulo('A', 10.0)
        self.titulo('A', 11.0)
        linha = self.criar_linha('A', valor=10.0)
        with patch.object(svc_candidatos, 'TETO_CANDIDATOS', 1):
            _r, _s, resultado = self.carregar(self.env, linha)
        dados = resultado[self.empresas['A'].id]
        self.assertTrue(dados.excedeu)
        self.assertEqual(dados.candidatos, ())

    # ----------------------------------------------------------- query budget
    def test_200_linhas_ate_10_queries(self):
        """Snapshot + candidates for 200 lines of one company: <= 10 queries.

        Measured warm (access-rule caches filled, record cache empty), as a
        request in production; the company policy (``contexto``) is loaded
        before, like the orchestrator does.  ``assertQueryCount`` demands an
        exact count in Odoo 19, so the bound is checked on ``sql_log_count``.
        """
        for i in range(30):
            self.titulo('A', 500.0 + i)
        journal = self.dados['A']['default_journal_bank']
        linhas = self.StLine.sudo().create([{
            'journal_id': journal.id, 'date': '2026-09-%02d' % (1 + i % 28),
            'payment_ref': 'PIX RECEBIDO %s CLIENTE %s' % (CNPJ, i), 'amount': 500.0 + i,
        } for i in range(200)]).sudo(False)
        empresa = self.empresas['A']
        self.carregar(self.env, linhas[:1])  # warm-up: access-rule caches, like in production
        self.env.flush_all()
        self.env.invalidate_all()
        config = svc_contexto.config_empresa(empresa)
        n0 = self.cr.sql_log_count
        registros, snaps = svc_snapshot.carregar(self.env, [('id', 'in', linhas.ids)])
        resultado = svc_candidatos.carregar(registros, snaps, {empresa.id: config})
        self.env.flush_all()
        consultas = self.cr.sql_log_count - n0
        _logger.info("snapshot + candidates for 200 lines: %s queries", consultas)
        self.assertEqual(len(snaps), 200)
        self.assertEqual(len(resultado[empresa.id].candidatos), 30)
        self.assertLessEqual(consultas, 10, "snapshot + candidates used %s queries" % consultas)

    # -------------------------------------------------------------- no sudo
    def test_servicos_sem_sudo(self):
        """Candidates, rules and patterns are read with the caller's rights (D-6). The only
        ``sudo`` allowed is the write of the computed rows in ``sugestoes._gravar`` and
        ``sugestoes.remover`` (audit A-1, V25: Operators only read ``gzc.sugestao``)."""
        pasta = Path(svc_candidatos.__file__).parent
        permitidas = {'sugestoes.py': {'_gravar', 'remover'}}
        for nome in ('snapshot.py', 'candidatos.py', 'contexto.py', 'sugestoes.py'):
            arvore = ast.parse((pasta / nome).read_text())
            com_sudo = set()
            for funcao in ast.walk(arvore):
                if not isinstance(funcao, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                       and n.func.attr == 'sudo' for n in ast.walk(funcao)):
                    com_sudo.add(funcao.name)
            soltas = [n for n in arvore.body if not isinstance(
                n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
            self.assertFalse(any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                                 and n.func.attr == 'sudo'
                                 for raiz in soltas for n in ast.walk(raiz)), nome)
            self.assertLessEqual(com_sudo, permitidas.get(nome, set()),
                                 "%s calls sudo() in %s" % (nome, sorted(com_sudo)))


@tagged('post_install', '-at_install', 'gzc_t9')
class TestD6Isolamento(CenarioT9):
    """D-6: an identical open item in company C is never a candidate of a line of A."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.titulo_c = cls.titulo('C', 777.77)
        cls.linha_a = cls.criar_linha('A', valor=777.77,
                                      texto='PIX RECEBIDO ZETA ORTODONTIA %s' % CNPJ,
                                      partner_id=cls.parceiro.id)

    def _assert_sem_c(self, env):
        _r, _s, resultado = self.carregar(env, self.linha_a)
        self.assertEqual(list(resultado), [self.empresas['A'].id])
        cands = resultado[self.empresas['A'].id].candidatos
        self.assertNotIn(self.titulo_c.id, [c.aml_id for c in cands])
        self.assertTrue(all(c.company_id == self.empresas['A'].id for c in cands))

    def _assert_sugestao_sem_c(self, env):
        capturados = []

        def motor_malicioso(linhas, candidatos, regras, padroes, pares, config,
                            linhas_contraparte=(), reservas=()):
            capturados.extend(candidatos)
            # Even an engine that "invents" the item of C must not get it stored.
            from odoo.addons.gz_conciliacao.motor import tipos
            return [tipos.Sugestao(
                linha_id=l.id, acao='casar', faixa='azul', exibicao='confira',
                camada='L8_valor', alvo=tipos.Alvo(aml_ids=(self.titulo_c.id,)),
                valor=l.valor) for l in linhas]

        svc_sugestoes._recalcular(env, [('id', '=', self.linha_a.id)], motor=motor_malicioso)
        self.assertTrue(capturados is not None)
        self.assertNotIn(self.titulo_c.id, [c.aml_id for c in capturados])
        sugestao = env['gzc.sugestao'].search([('statement_line_id', '=', self.linha_a.id)])
        self.assertEqual(len(sugestao), 1)
        self.assertNotIn(self.titulo_c, sugestao.aml_ids)
        self.assertEqual(sugestao.company_id, self.empresas['A'])

    def test_d6_servico(self):
        self.assertEqual(self.titulo_c.company_id, self.empresas['C'])
        self._assert_sem_c(self.env)
        self._assert_sugestao_sem_c(self.env)

    def test_d6_usuario_multiempresa(self):
        env = self.env_usuario_multi('A')
        self.assertEqual(env.companies, self.empresas['A'] | self.empresas['C'])
        self._assert_sem_c(env)
        self._assert_sugestao_sem_c(env)

    def test_d6_env_companies_com_c_atual(self):
        env = self.env_usuario_multi('C')
        self.assertEqual(env.company, self.empresas['C'])
        self._assert_sem_c(env)
        self._assert_sugestao_sem_c(env)

    def test_d6_superusuario_caminho_do_cron(self):
        env = self.env(su=True, context=dict(
            self.env.context, allowed_company_ids=self.todas_empresas.ids))
        self._assert_sem_c(env)
        self._assert_sugestao_sem_c(env)

    def test_d6_titulo_identico_em_a_aparece(self):
        """Control: the same item in A *is* a candidate (the filter is not too strong)."""
        titulo_a = self.titulo('A', 777.77)
        _r, _s, resultado = self.carregar(self.env_usuario_multi('C'), self.linha_a)
        self.assertIn(titulo_a.id, [c.aml_id for c in resultado[self.empresas['A'].id].candidatos])
