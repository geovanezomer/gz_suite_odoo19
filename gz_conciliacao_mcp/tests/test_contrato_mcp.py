# -*- coding: utf-8 -*-
"""Contract of the MCP reconciliation tools after the bridge (T16).

1. **Same format**: each scenario of ``cenarios.py`` was run against the OLD tools
   (database without this bridge, ``tools/capturar_fixtures.py``) and the shape of the
   answer is in ``fixtures/<tool>.json``. Here the same scenarios run with the bridge:
   every old key (top level and nested) must still be in the answer.
2. **Old engine never called**: the same scenarios run with observers on the old engine
   (arbiter, scoring, old memory/decision trail, ``gz_calcular_sugestao``,
   ``action_gz_*``, old OFX parser and review); every counter must stay at 0 — the old
   tools fail this test by construction.
3. **The bridge wins** the method resolution, adds no ``ai.tool`` record and every
   adapter stays ≤ 30 lines.
"""
import inspect
import json
import logging
import os
from collections import Counter
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from odoo.addons.gz_conciliacao.services import aplicador, versoes
from odoo.addons.gz_mcp.models import mcp_banco
from odoo.addons.gz_mcp.models.ai_tool_core import _GZ_BUILTIN_TOOLS
from odoo.addons.gz_mcp.models.conciliacao_revisao import RevisaoConciliacao

from . import cenarios
from ..models import ai_tool_conciliacao

_logger = logging.getLogger(__name__)
PASTA = os.path.join(os.path.dirname(__file__), 'fixtures')

#: Old engine entry points (model, method). Absent ones are skipped.
MOTOR_ANTIGO = [
    ('ai.tool', m) for m in (
        '_gz_arbitrar', '_gz_fonte_titulo', '_gz_fonte_memorias', '_gz_fonte_regra',
        '_gz_fonte_transferencia', '_gz_candidatos_pontuados', '_gz_pontuar',
        '_gz_regra_configurada', '_gz_resolver_conciliacao', '_gz_validar_conciliacao',
        '_gz_aplicar_conciliacao', '_gz_conta_da_diferenca', '_gz_registrar_decisao',
        '_gz_metodo_da_conciliacao', '_gz_detectar_duplicadas', '_gz_buscar_diario_banco',
        '_gz_adivinhar_parceiro', '_gz_sugerir_conta', '_gz_aprender_conta',
        '_gz_reclassificar', '_gz_casar_outra_perna', '_gz_transferir_aplicar',
        '_gz_lote_extrato_aplicar', '_gz_regra_aplicar', '_gz_extrato_lancar_aplicar',
        '_gz_extrato_lancar_planejar', '_gz_contar_ocorrencias')
] + [
    ('account.bank.statement.line', 'gz_calcular_sugestao'),
    ('account.bank.statement.line', 'action_gz_aceitar_todas_verdes'),
    ('account.bank.statement.line', 'action_gz_cc_lancar'),
    ('gz.conciliacao.memoria', 'gz_consultar'),
    ('gz.conciliacao.memoria', 'gz_registrar'),
    ('gz.conciliacao.memoria', 'gz_aprender_do_historico'),
    ('gz.conciliacao.decisao', 'gz_registrar'),
    ('gz.conciliacao.decisao', 'gz_taxa_de_acerto'),
    ('gz.conciliacao.decisao', 'gz_onde_erra'),
    ('gz.conta.memoria', 'gz_sugerir'),
    ('gz.conta.memoria', 'gz_registrar'),
    ('gz.extrato.importado', 'action_desfazer'),
]


def _fixtures():
    saida = {}
    for nome in sorted(os.listdir(PASTA)):
        if nome.endswith('.json') and not nome.startswith('_'):
            with open(os.path.join(PASTA, nome)) as arquivo:
                saida[nome[:-5]] = json.load(arquivo)
    return saida


@tagged('post_install', '-at_install', 'gz_conciliacao_mcp')
class TestContratoMcp(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ctx = cenarios.preparar(cls.env)
        cls.fixtures = _fixtures()

    def _rodar(self):
        return cenarios.rodar(self.ctx, 'novo', cenarios.chamador(self.ctx))

    # ------------------------------------------------------------ 1. format
    def test_formato_igual_ao_antigo(self):
        """Every key the old tool returned is still returned (fixtures of the old tools)."""
        self.assertGreaterEqual(len(self.fixtures), 20, "fixtures missing: run the capture")
        resultados = self._rodar()
        nao_comparaveis = []
        for ferramenta, por_cenario in self.fixtures.items():
            for cenario, antigo in por_cenario.items():
                with self.subTest(ferramenta=ferramenta, cenario=cenario):
                    novo = resultados.get(ferramenta, {}).get(cenario)
                    self.assertIsNotNone(novo, "scenario not run with the bridge")
                    self.assertNotIn('__erro__', novo, novo.get('__erro__'))
                    forma = cenarios.forma(novo)
                    faltam = set(antigo['chaves']) - set(forma['chaves'])
                    self.assertFalse(faltam, "keys removed: %s" % sorted(faltam))
                    for chave, subchaves in antigo['aninhadas'].items():
                        if not subchaves:
                            continue
                        novas = forma['aninhadas'].get(chave)
                        if novas is None and chave.endswith('[]') \
                                and novo.get(chave[:-2]) == []:
                            nao_comparaveis.append('%s.%s.%s' % (ferramenta, cenario, chave))
                            continue
                        self.assertIsNotNone(novas, "%s is no longer a dict/list of dicts" % chave)
                        faltam = set(subchaves) - set(novas)
                        self.assertFalse(faltam, "%s: keys removed %s" % (chave, sorted(faltam)))
        _logger.info("T16 contract: %s tools / %s scenarios compared; empty lists (nested keys "
                     "not comparable): %s", len(self.fixtures),
                     sum(len(v) for v in self.fixtures.values()), nao_comparaveis)

    def test_escritas_passam_pelo_gzc(self):
        """Writes of the scenarios are decisions of gz_conciliacao (canal mcp / lote)."""
        self._rodar()
        Decisao = self.env['gzc.decisao']
        self.assertTrue(Decisao.search_count([('canal', '=', 'mcp')]),
                        "conciliar_aplicar/extrato_lancar must record gzc.decisao canal=mcp")
        self.assertTrue(self.env['gzc.importacao'].search_count([]),
                        "ofx_importar must create a gzc.importacao")
        self.assertTrue(self.env['account.reconcile.model'].search_count(
            [('name', '=', 'Auto: TARIFA PACOTE SERVICOS')]),
            "extrato_virar_regra must save the rule through gzc.api.regra_salvar")

    # ------------------------------------------------------ 2. old engine
    def test_nenhuma_ferramenta_chama_o_motor_antigo(self):
        """Counted only while a tool runs: scenario setup (e.g. posting an invoice, which
        feeds the invoice-account memory of gz_mcp) is not a tool call."""
        contador, estado, patches = Counter(), {'ferramenta': None}, []

        def observar(alvo, nome, rotulo):
            original = getattr(alvo, nome)

            def observador(*args, **kwargs):
                if estado['ferramenta']:
                    contador['%s <- %s' % (rotulo, estado['ferramenta'])] += 1
                return original(*args, **kwargs)
            patches.append(patch.object(alvo, nome, observador))

        for modelo, metodo in MOTOR_ANTIGO:
            if modelo in self.env and hasattr(type(self.env[modelo]), metodo):
                observar(type(self.env[modelo]), metodo, '%s.%s' % (modelo, metodo))
        observar(mcp_banco, 'parse_ofx', 'gz_mcp.ofx_parser.parse_ofx')
        observar(RevisaoConciliacao, 'revisar', 'RevisaoConciliacao.revisar')
        self.assertGreater(len(patches), 20)
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        chamar = cenarios.chamador(self.ctx)

        def chamar_observado(nome, params):
            estado['ferramenta'] = nome
            try:
                return chamar(nome, params)
            finally:
                estado['ferramenta'] = None
        resultados = cenarios.rodar(self.ctx, 'novo', chamar_observado)
        self.assertFalse(+contador, "old engine called: %s" % dict(contador))
        rodadas = sum(1 for por in resultados.values() for r in por.values()
                      if '__erro__' not in r)
        self.assertGreaterEqual(rodadas, 30, "too few scenarios ran to prove anything")

    # ------------------------------------------------------- 3. structure
    def test_ponte_vence_e_nao_cria_ferramenta(self):
        Classe = type(self.env['ai.tool'])
        ferramentas = sorted(self.fixtures)
        for ferramenta in ferramentas:
            metodo = _GZ_BUILTIN_TOOLS[ferramenta]
            with self.subTest(ferramenta=ferramenta):
                funcao = getattr(Classe, metodo)
                self.assertEqual(funcao.__module__, ai_tool_conciliacao.__name__,
                                 "%s is not answered by the bridge" % metodo)
        self.assertFalse(self.env['ir.model.data'].search_count(
            [('module', '=', 'gz_conciliacao_mcp'), ('model', '=', 'ai.tool')]))

    def test_adaptadores_ate_30_linhas(self):
        classe = ai_tool_conciliacao.AiToolConciliacaoMcp
        for nome, funcao in vars(classe).items():
            if callable(funcao) and nome.startswith(('_gz_', '_gzcm_')):
                with self.subTest(metodo=nome):
                    self.assertLessEqual(len(inspect.getsourcelines(funcao)[0]), 30)

    def test_sem_prefixo_gzc_no_ai_tool(self):
        """``gz_mcp_clinica`` owns ``_gzc_*`` on ai.tool: the bridge uses ``_gzcm_``."""
        nomes = [n for n in vars(ai_tool_conciliacao.AiToolConciliacaoMcp)
                 if n.startswith('_gzc_')]
        self.assertFalse(nomes)


@tagged('post_install', '-at_install', 'gz_conciliacao_mcp')
class TestIsolamentoMcp(AccountTestInvoicingCommon):
    """Multi-company: a line of another company is never read nor written through MCP."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.outra = cls.setup_other_company(name='GZC T16 Outra')
        cls.ctx = cenarios.preparar(cls.env)
        cls.linha_outra = cls.env['account.bank.statement.line'].create({
            'journal_id': cls.outra['default_journal_bank'].id, 'date': '2026-09-10',
            'payment_ref': 'PIX DE OUTRA EMPRESA', 'amount': 99.0})

    def test_linha_de_outra_empresa_e_recusada(self):
        chamar = cenarios.chamador(self.ctx)
        for nome, params in (
                ('conciliar_sugerir', {'statement_line_id': self.linha_outra.id}),
                ('extrato_adiar', {'statement_line_id': self.linha_outra.id, 'motivo': 'x'}),
                ('extrato_lancar', {'statement_line_id': self.linha_outra.id,
                                    'conta': self.ctx['despesa'].code})):
            with self.subTest(ferramenta=nome), self.assertRaises(UserError):
                chamar(nome, params)
        self.assertFalse(self.linha_outra.gzc_adiada_ate)
        self.assertFalse(self.env['gzc.decisao'].search_count(
            [('statement_line_id', '=', self.linha_outra.id)]))

    def test_fila_nao_mostra_outra_empresa(self):
        resposta = cenarios.chamador(self.ctx)('fila_conciliacao', {})
        self.assertNotIn(self.linha_outra.id, [l['id'] for l in resposta['linhas']])
        self.assertTrue(all(l['empresa'] == self.ctx['company'].name for l in resposta['linhas']))


@tagged('post_install', '-at_install')
class TestDesconciliarLinhaCorrigidaMcp(TransactionCase):
    """CONC12 N4 (owner's decision 3): ``desconciliar_linhas`` on a corrected line is a TOTAL
    undo — the adapter only passes ``total=True`` to ``gzc.api.desfazer``; the rule lives in
    ``aplicador.desfazer``. Without it the line would go back to its previous version while the
    gateway unmatches the invoice."""

    def test_desconciliar_linha_corrigida_volta_a_pendentes(self):
        ctx = cenarios.preparar(self.env)
        env = self.env(user=ctx['user'])
        fatura, aml = cenarios._fatura(ctx, 100.0)
        linha = cenarios._linha(ctx, 99.0, 'PIX TRUXTON CLINICA')
        despesa2 = self.env['account.account'].create({
            'code': '6.99.77', 'name': 'GZC T16 Write-off', 'account_type': 'expense',
            'company_ids': [Command.set(ctx['company'].ids)]})
        aplicador.aplicar(env, linha.with_env(env), {
            'acao': 'casar', 'aml_ids': aml.ids, 'justificativa': 'desconto',
            'diferenca': {'modo': 'baixar', 'account_id': ctx['despesa'].id}}, 'c12-n4-a')
        dif = linha.move_id.line_ids.filtered(lambda l: l.account_id == ctx['despesa'])
        versoes.corrigir(env, linha.with_env(env),
                         [{'aml_id': dif.id, 'account_id': despesa2.id}], 'conta', 'c12-n4-b')
        self.assertEqual(versoes.versao_vigente(env, linha).resultado, 'corrigida')
        chamar = cenarios.chamador(ctx)
        plano = chamar('desconciliar_linhas', {'move_line_ids': aml.ids})
        self.assertTrue(plano['token'])
        res = chamar('desconciliar_linhas', {'token': plano['token']})
        self.assertEqual(res['linhas_extrato_desfeitas'], [linha.id])
        linha.invalidate_recordset()
        fatura.invalidate_recordset()
        self.assertFalse(linha.is_reconciled, "back to Pending, not to the previous version")
        self.assertEqual(linha.gzc_estado, 'pendente')
        self.assertEqual(fatura.payment_state, 'not_paid')
        self.assertFalse(versoes.versao_vigente(env, linha))
