# -*- coding: utf-8 -*-
"""T10 — API performance (decisao_admin §5 T10, §6 item 10): ``fila`` of 80 lines
P95 ≤ 800 ms and ``aplicar`` ≤ 400 ms with 5 companies and 3 000 lines.

Separate tag (``gzc_desempenho``), not in the standard run::

    -d <db> -i gz_conciliacao --test-tags gzc_desempenho
"""
import logging
import time

from odoo import Command
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import sugestoes

from .common_gzc import SIGLAS, GzcCommon

_logger = logging.getLogger(__name__)

LINHAS_POR_EMPRESA = 600       # 5 × 600 = 3 000 statement lines
TITULOS_POR_EMPRESA = 120
RODADAS_FILA = 20
RODADAS_APLICAR = 10
P95_FILA_MS = 800
MAX_APLICAR_MS = 400


def _p95(amostras):
    ordenadas = sorted(amostras)
    return ordenadas[max(int(round(0.95 * len(ordenadas))) - 1, 0)]


@tagged('-standard', 'gzc_desempenho', 'post_install', '-at_install')
class TestApiDesempenho(GzcCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        inicio = time.monotonic()
        StLine = cls.env['account.bank.statement.line'].sudo()
        Move = cls.env['account.move'].sudo()
        parceiros = cls.env['res.partner'].create([
            {'name': 'Fornecedor %03d' % i, 'company_id': False} for i in range(40)])
        cls.linhas = {}
        for n, sigla in enumerate(SIGLAS):
            dados = cls.dados[sigla]
            empresa = dados['company']
            journal = dados['default_journal_bank']
            vals = []
            for i in range(LINHAS_POR_EMPRESA):
                valor = round((-1 if i % 3 else 1) * (10 + (i * 7919 + n) % 4000 + i / 100.0), 2)
                vals.append({
                    'journal_id': journal.id,
                    'date': '2026-%02d-%02d' % (7 + i % 3, 1 + i % 28),
                    'payment_ref': 'PIX %s %s FORNECEDOR %03d' % (
                        'ENVIADO' if valor < 0 else 'RECEBIDO', sigla, i % 40),
                    'amount': valor,
                })
            cls.linhas[sigla] = StLine.with_company(empresa).create(vals)
            titulos = []
            for i in range(TITULOS_POR_EMPRESA):
                valor = round(10 + (i * 7919 + n) % 4000 + i / 100.0, 2)
                pagar = bool(i % 3)
                conta = dados['default_account_payable' if pagar else 'default_account_receivable']
                contra = dados['default_account_expense' if pagar else 'default_account_revenue']
                sinal = -1 if pagar else 1
                titulos.append({
                    'move_type': 'entry', 'journal_id': dados['default_journal_misc'].id,
                    'date': '2026-07-01',
                    'line_ids': [
                        Command.create({'account_id': conta.id, 'partner_id': parceiros[i % 40].id,
                                        'balance': sinal * valor,
                                        'date_maturity': '2026-%02d-%02d' % (7 + i % 3, 1 + i % 28),
                                        'name': 'NF %d' % (1000 + i)}),
                        Command.create({'account_id': contra.id, 'balance': -sinal * valor,
                                        'name': 'Contra'}),
                    ],
                })
            Move.with_company(empresa).create(titulos).action_post()
        cls.env.flush_all()
        _logger.info("gzc desempenho: data generated in %.1f s", time.monotonic() - inicio)

    def test_fila_e_aplicar(self):
        env = self.env(context=dict(self.env.context,
                                    allowed_company_ids=self.todas_empresas.ids))
        Api = env['gzc.api']
        # Steady state: suggestions already computed by the job for every pending line.
        inicio = time.monotonic()
        for sigla in SIGLAS:
            sugestoes.recalcular(env, linhas=self.linhas[sigla])
        env.flush_all()
        _logger.info("gzc desempenho: suggestions for 3000 lines in %.1f s",
                     time.monotonic() - inicio)

        amostras = []
        for rodada in range(RODADAS_FILA):
            filtros = {'aba': ('pendentes', 'prontos', 'pendentes', 'aguardando_par')[rodada % 4]}
            env.invalidate_all()
            t0 = time.perf_counter()
            res = Api.fila(filtros, offset=(rodada % 5) * 80, limit=80)
            env.flush_all()
            amostras.append((time.perf_counter() - t0) * 1000)
            if filtros['aba'] == 'pendentes':
                self.assertEqual(len(res['linhas']), 80)
        p95 = _p95(amostras)

        # Stale page (suggestions older than 10 min): fila recalculates the 80 lines.
        self.env.cr.execute("UPDATE gzc_sugestao SET calculada_em = calculada_em - interval '1 hour'")
        frias = []
        for rodada in range(5):
            env.invalidate_all()
            t0 = time.perf_counter()
            Api.fila({'aba': 'pendentes'}, offset=rodada * 80, limit=80)
            env.flush_all()
            frias.append((time.perf_counter() - t0) * 1000)
        _logger.info("gzc desempenho: fila with 80 stale suggestions: max %.0f ms (n=%s)",
                     max(frias), len(frias))

        despesa = {s: self.dados[s]['default_account_expense'] for s in SIGLAS}
        tempos = []
        for i in range(RODADAS_APLICAR):
            sigla = SIGLAS[i % len(SIGLAS)]
            linha = self.linhas[sigla].filtered(lambda l: l.amount < 0 and not l.is_reconciled)[i]
            env.invalidate_all()
            t0 = time.perf_counter()
            res = Api.aplicar(linha.id, {'acao': 'lancar', 'rateio': [
                {'account_id': despesa[sigla].id, 'valor': abs(linha.amount)}]}, 'perf-%s' % i)
            env.flush_all()
            tempos.append((time.perf_counter() - t0) * 1000)
            self.assertTrue(res['ok'])
        p95_aplicar = _p95(tempos)
        _logger.info(
            "gzc desempenho: fila 80 lines P95 %.0f ms (min %.0f, max %.0f, n=%s); "
            "aplicar P95 %.0f ms (min %.0f, max %.0f, n=%s)",
            p95, min(amostras), max(amostras), len(amostras),
            p95_aplicar, min(tempos), max(tempos), len(tempos))
        self.assertLessEqual(p95, P95_FILA_MS, "fila P95 %.0f ms" % p95)
        self.assertLessEqual(p95_aplicar, MAX_APLICAR_MS, "aplicar P95 %.0f ms" % p95_aplicar)
