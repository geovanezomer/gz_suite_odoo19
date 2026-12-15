# -*- coding: utf-8 -*-
"""T6 — concurrency of the application kernel with two real database cursors.

Not part of the standard run (it commits setup data): run it with
``--test-tags gzc_concorrencia``. Each scenario keeps transaction 1 open
(holding its row locks) while transaction 2 tries the same thing; the kernel
must refuse with a readable ``LockError`` instead of waiting or booking twice.
Setup data is committed in its own cursor and removed at the end.

Same key (V27, audit findings B-2/B-3): the second request of the same click waits for the
first one and, once the RPC layer retries it (``odoo.service.model.retrying``, as every
JSON-RPC call is run), answers ``repetida=True`` — never a raw ``IntegrityError``.
"""
import sys
import threading
import time
import traceback
import uuid
from functools import partial
from unittest.mock import patch

from odoo import Command, api
from odoo.exceptions import LockError
from odoo.modules.registry import Registry
from odoo.orm.environments import Transaction
from odoo.service.model import retrying
from odoo.tests import BaseCase, tagged
from odoo.tests.common import get_db_name

from odoo.addons.gz_conciliacao.services import aplicador, auditoria

MENSAGEM = 'Someone else is reconciling'


@tagged('-standard', 'gzc_concorrencia', 'post_install', '-at_install')
class TestAplicadorConcorrencia(BaseCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Real cursors (no test cursor): each one is an independent transaction.
        cls.registry = Registry(get_db_name())

    def _env(self, cr):
        if cr.transaction is None:
            # ``Environment`` would look the registry up by name, which waits for the registry
            # lock the test runner holds: a cursor opened in another thread would block there.
            cr.transaction = Transaction(self.registry)
        return api.Environment(cr, api.SUPERUSER_ID, {})(su=True)

    def setUp(self):
        super().setUp()
        with self.registry.cursor() as cr:
            env = self._env(cr)
            company = env['res.company'].search([('chart_template', '!=', False)], limit=1)
            self.assertTrue(company, "the test database needs a company with a chart of accounts")
            env = env(context={'allowed_company_ids': company.ids})
            journal = env['account.journal'].search(
                [('company_id', '=', company.id), ('type', '=', 'bank')], limit=1)
            misc = env['account.journal'].search(
                [('company_id', '=', company.id), ('type', '=', 'general')], limit=1)
            Account = env['account.account'].with_company(company)
            recebivel = Account.search([('account_type', '=', 'asset_receivable'),
                                        *Account._check_company_domain(company)], limit=1)
            receita = Account.search([('account_type', '=', 'income'),
                                      *Account._check_company_domain(company)], limit=1)
            parceiro = env['res.partner'].create({'name': 'GZC concorrência'})
            titulo = env['account.move'].create({
                'move_type': 'entry', 'journal_id': misc.id, 'date': '2026-09-01',
                'line_ids': [
                    Command.create({'account_id': recebivel.id, 'partner_id': parceiro.id,
                                    'balance': 100.0, 'name': 'Title'}),
                    Command.create({'account_id': receita.id, 'balance': -100.0,
                                    'name': 'Counterpart'}),
                ]})
            titulo.action_post()
            linhas = env['account.bank.statement.line'].create([
                {'journal_id': journal.id, 'date': '2026-09-10', 'amount': 100.0,
                 'payment_ref': 'GZC CONCORRENCIA %s' % i} for i in (1, 2)])
            self.ids = {
                'company': company.id,
                'parceiro': parceiro.id,
                'titulo_move': titulo.id,
                'titulo': titulo.line_ids.filtered(lambda l: l.account_id == recebivel).id,
                'linhas': linhas.ids,
            }
            cr.commit()
        self.addCleanup(self._limpar)

    def _limpar(self):
        with self.registry.cursor() as cr:
            env = self._env(cr)(context={'allowed_company_ids': [self.ids['company']]})
            linhas = env['account.bank.statement.line'].browse(self.ids['linhas']).exists()
            env['gzc.decisao'].search([('statement_line_id', 'in', linhas.ids)]).unlink()
            env['gzc.lote'].search([('chave', 'like', 'gzc-conc-%')]).unlink()
            linhas.filtered('is_reconciled').action_undo_reconciliation()
            linhas.unlink()
            titulo = env['account.move'].browse(self.ids['titulo_move']).exists()
            titulo.button_draft()
            titulo.with_context(force_delete=True).unlink()
            env['res.partner'].browse(self.ids['parceiro']).unlink()
            cr.commit()

    def _decisao(self):
        return {'acao': 'casar', 'aml_ids': [self.ids['titulo']]}

    def _linha(self, env, indice):
        return env['account.bank.statement.line'].with_context(
            allowed_company_ids=[self.ids['company']]).browse(self.ids['linhas'][indice])

    def test_mesma_linha_em_dois_cursores(self):
        """Double click in two tabs (different keys): the second gets a readable LockError."""
        with self.registry.cursor() as cr1, self.registry.cursor() as cr2:
            env1, env2 = self._env(cr1), self._env(cr2)
            res = aplicador.aplicar(env1, self._linha(env1, 0), self._decisao(), 'aba-1')
            self.assertTrue(res['ok'])
            with self.assertRaises(LockError) as erro:
                aplicador.aplicar(env2, self._linha(env2, 0), self._decisao(), 'aba-2')
            self.assertIn(MENSAGEM, str(erro.exception))
            self.assertFalse(env2['gzc.decisao'].search(
                [('statement_line_id', '=', self.ids['linhas'][0])]))
            cr2.rollback()
            cr1.rollback()

    def test_duas_linhas_mesmo_titulo(self):
        """Two lines never consume the same open item: the second waits for nothing and fails."""
        with self.registry.cursor() as cr1, self.registry.cursor() as cr2:
            env1, env2 = self._env(cr1), self._env(cr2)
            aplicador.aplicar(env1, self._linha(env1, 0), self._decisao(), 'linha-1')
            with self.assertRaises(LockError) as erro:
                aplicador.aplicar(env2, self._linha(env2, 1), self._decisao(), 'linha-2')
            self.assertIn(MENSAGEM, str(erro.exception))
            linha2 = self._linha(env2, 1)
            self.assertFalse(linha2.is_reconciled)
            cr2.rollback()
            cr1.rollback()

    # ------------------------------------------------------------ same key (V27)
    def _em_paralelo(self, funcao):
        """Run ``funcao(env)`` in another thread and cursor, under the RPC retry loop."""
        saida = {}

        def alvo():
            try:
                with self.registry.cursor() as cr:
                    env = self._env(cr)
                    saida['resultado'] = retrying(partial(funcao, env), env)
            except Exception as erro:  # noqa: BLE001 - reported by the test
                saida['erro'] = erro

        # ``retrying`` resets the transaction between tries, which looks the registry up by
        # name (blocked by the test runner's registry lock): here it only clears the caches,
        # the registry being the same one.
        reset = patch.object(Transaction, 'reset', Transaction.clear)
        reset.start()
        self.addCleanup(reset.stop)
        fio = threading.Thread(target=alvo, daemon=True)
        fio.start()
        return fio, saida

    def _esperar(self, fio, segundos=60):
        fio.join(segundos)
        if fio.is_alive():
            pilha = ''.join(traceback.format_stack(sys._current_frames()[fio.ident]))
            self.fail("the parallel request is still running:\n%s" % pilha)

    def test_mesma_chave_em_andamento_devolve_repetida(self):
        """B-2: double click with the SAME key while the first one is still saving."""
        chave = 'gzc-conc-k-%s' % uuid.uuid4().hex
        with self.registry.cursor() as cr1:
            env1 = self._env(cr1)
            res = aplicador.aplicar(env1, self._linha(env1, 0), self._decisao(), chave)
            self.assertTrue(res['ok'])
            with self.assertNoLogs('odoo.sql_db', level='ERROR'):
                fio, saida = self._em_paralelo(lambda env: aplicador.aplicar(
                    env, self._linha(env, 0), self._decisao(), chave))
                time.sleep(1.5)       # the second request is waiting for the first one
                cr1.commit()
                self._esperar(fio)
        self.assertNotIn('erro', saida, saida.get('erro'))
        self.assertTrue(saida['resultado']['repetida'])
        self.assertEqual(saida['resultado']['decisao_id'], res['decisao_id'])

    def test_lote_mesma_chave_concorrente(self):
        """B-3: two ``obter_lote`` of the same key at the same time end in one batch."""
        chave = 'gzc-conc-lote-%s' % uuid.uuid4().hex
        with self.registry.cursor() as cr1:
            env1 = self._env(cr1)(context={'allowed_company_ids': [self.ids['company']]})
            company = env1['res.company'].browse(self.ids['company'])
            lote, existia = auditoria.obter_lote(env1, company, chave, 'confirmar')
            self.assertFalse(existia)
            # B-8 (V32): the race is settled before the INSERT — no "bad query" ERROR line.
            with self.assertNoLogs('odoo.sql_db', level='ERROR'):
                fio, saida = self._em_paralelo(lambda env: auditoria.obter_lote(
                    env, env['res.company'].browse(self.ids['company']), chave, 'confirmar'))
                time.sleep(1.5)
                cr1.commit()
                self._esperar(fio)
        self.assertNotIn('erro', saida, saida.get('erro'))
        self.assertEqual(saida['resultado'][0].id, lote.id)
        self.assertTrue(saida['resultado'][1], "the second call sees the existing batch")
