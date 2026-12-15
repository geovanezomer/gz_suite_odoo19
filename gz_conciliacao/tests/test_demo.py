# -*- coding: utf-8 -*-
"""T22 — demo data covers every state of the Reconcile screen (decisao_admin §5 T22).

Runs only on a database installed WITH demo data (``--with-demo``); otherwise skipped.
"""
from collections import Counter

from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_conciliacao.models.gzc_demo import EMPRESA


@tagged('post_install', '-at_install')
class TestDemo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env['res.company'].search([('name', '=', EMPRESA['name'])])

    def setUp(self):
        super().setUp()
        if not self.empresa:
            self.skipTest("database installed without demo data")

    def test_demo_cobre_todos_os_estados(self):
        linhas = self.env['account.bank.statement.line'].search(
            [('company_id', '=', self.empresa.id)])
        self.assertGreaterEqual(len(linhas), 60)
        estados = Counter(linhas.mapped('gzc_estado'))
        self.assertGreaterEqual(estados['adiada'], 2)
        self.assertGreaterEqual(estados['conciliada'], 5, "previous month already reconciled")
        exibicao = Counter((l.gzc_sugestao_id.exibicao, l.gzc_sugestao_id.camada)
                           for l in linhas if l.gzc_estado == 'pendente')
        por_exibicao = Counter()
        for (exib, _camada), n in exibicao.items():
            por_exibicao[exib] += n
        self.assertGreaterEqual(por_exibicao['pronto'], 15)
        self.assertGreaterEqual(por_exibicao['confira'], 5)
        self.assertGreaterEqual(por_exibicao['atencao'], 2)
        self.assertGreaterEqual(por_exibicao['sem'], 5)
        camadas = {c for (_e, c) in exibicao}
        for camada in ('L1_transferencia', 'L2_documento', 'L3_regra', 'L4_parceiro',
                       'L7_padrao', 'L0_prefiltro'):
            self.assertIn(camada, camadas, "demo misses layer %s" % camada)
        self.assertTrue(linhas.filtered('gzc_possivel_duplicata'))
        self.assertTrue(self.env['gzc.importacao'].search([('company_id', '=', self.empresa.id)]),
                        "the current statement comes through the real importer")

    def test_demo_sem_configuracao_pendente(self):
        admin = self.env.ref('base.user_admin')
        self.assertTrue(admin.has_group('gz_conciliacao.group_gzc_gestor'))
        api = self.env['gzc.api'].with_user(admin).with_context(
            allowed_company_ids=[self.empresa.id])
        fila = api.fila({'company_ids': [self.empresa.id], 'aba': 'pendentes'})
        self.assertEqual(fila['config_pendente'], [])
        self.assertGreaterEqual(fila['contadores']['prontos'], 15)
