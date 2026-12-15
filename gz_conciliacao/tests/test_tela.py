# -*- coding: utf-8 -*-
"""T12 — server side of the Reconcile screen: company short code (V16), dashboard button,
screen strips (learning / quality), balance explanation hook and the SCSS bundle."""
import re
from pathlib import Path

from lxml import etree

from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import apresentacao

from .test_api import ApiCommon

STATIC = Path(__file__).resolve().parent.parent / 'static'


@tagged('post_install', '-at_install', 'gzc_t12')
class TestTela(ApiCommon):

    def test_sigla_v16_campo_settings_e_api(self):
        A = self.empresas['A']
        self.assertEqual(self.env['res.company']._fields['gzc_sigla'].size, 6)
        self.assertFalse(A.gzc_sigla)
        self.assertTrue(apresentacao.sigla(A), "empty → initials of the name")
        settings = self.env['res.config.settings'].sudo().with_company(A).create({})
        settings.gzc_sigla = 'for'
        settings.execute()
        self.assertEqual(A.gzc_sigla, 'for')
        linha = self.criar_linha('A', valor=-12.0, texto='QUALQUER')
        fila = self.api(self.operador).fila({})
        item = next(l for l in fila['linhas'] if l['id'] == linha.id)
        self.assertEqual(item['empresa']['sigla'], 'FOR', "upper case, from the field")
        self.assertEqual(fila['empresas_marcadas'][0]['sigla'], 'FOR')
        self.assertEqual(self.api(self.operador).detalhe(linha.id)['linha']['empresa']['sigla'], 'FOR')
        # The settings view shows the field (Manager block).
        arch = self.env.ref('gz_conciliacao.res_config_settings_view_form_gzc').arch_db
        self.assertIn('name="gzc_sigla"', arch)

    def test_botao_do_painel_do_diario(self):
        view = self.env.ref('gz_conciliacao.account_journal_dashboard_kanban_view_gzc')
        self.assertEqual(view.inherit_id, self.env.ref('account.account_journal_dashboard_kanban_view'))
        combinada = self.env['account.journal'].get_view(
            self.env.ref('account.account_journal_dashboard_kanban_view').id, 'kanban')['arch']
        botoes = etree.fromstring(combinada).xpath(
            "//div[@name='bank_cash_buttons']/button[@name='action_gzc_conciliar']")
        self.assertEqual(len(botoes), 1)
        self.assertIn('number_to_reconcile', etree.tostring(botoes[0]).decode())
        journal = self.dados['A']['default_journal_bank']
        acao = journal.action_gzc_conciliar()
        self.assertEqual(acao['tag'], 'gz_conciliacao.conciliar')
        self.assertEqual(acao['params']['journal_ids'], [journal.id])
        # The client action reads exactly these params.
        fonte = (STATIC / 'src' / 'conciliar' / 'conciliar_action.js').read_text(encoding='utf-8')
        self.assertIn('params.journal_ids', fonte)

    def test_painel_info_aprendizado_e_qualidade(self):
        vazio = self.api(self.operador).painel_info()
        self.assertEqual(vazio['aprendizado'], {'n': 0, 'meses': 12})
        for i in range(3):
            linha = self.criar_linha('A', valor=-20.0 - i, texto='ESTACIONAMENTO CENTRAL %s' % i)
            self.api(self.operador).aplicar(linha.id, {'acao': 'lancar', 'rateio': [
                {'account_id': self.despesa.id, 'valor': 20.0 + i}]}, 'k-%s' % i)
        info = self.assert_json(self.api(self.operador).painel_info())
        n = self.env['gzc.padrao.evento'].search_count([('tipo', '=', 'positivo')])
        self.assertTrue(n, "applying through the API teaches patterns (T8)")
        self.assertEqual(info['aprendizado']['n'], len(self.env['gzc.padrao.evento'].search(
            [('tipo', '=', 'positivo')]).statement_line_id))
        self.assertEqual(info['qualidade']['contagens']['decisoes'], 3)
        # Isolation: a user of B only sees B.
        op_b = self.criar_usuario('gzc_t12_op_b', 'gz_conciliacao.group_gzc_operador', ('B',))
        self.assertEqual(self.api(op_b, ('B',)).painel_info()['aprendizado']['n'], 0)

    def test_saldo_da_fila_traz_o_diario(self):
        journal = self.dados['A']['default_journal_bank']
        self.criar_linha('A', valor=10.0)
        saldo = self.api(self.operador).fila({'journal_ids': [journal.id]})['saldo']
        self.assertEqual(saldo['journal_id'], journal.id)
        sem = self.api(self.operador_ab, ('A', 'B')).fila({})['saldo']
        self.assertFalse(sem['journal_id'])
        self.assertFalse(sem['banco'])

    def test_bundle_scss_compila(self):
        """A SCSS error does not fail the page, it silently falls back to the old style."""
        bundle = self.env['ir.qweb']._get_asset_bundle('web.assets_backend', js=False)
        bundle.preprocess_css()
        self.assertFalse(bundle.css_errors, bundle.css_errors)

    def test_tours_registrados(self):
        fonte = (STATIC / 'tests' / 'tours' / 'conciliar_tours.js').read_text(encoding='utf-8')
        nomes = re.findall(r'tours\.add\("(gzc_tour_\d_[a-z_]+)"', fonte)
        self.assertEqual(len(nomes), 8)   # T12 (6) + audit: Check with an account change, 100 lines
        teste = (Path(__file__).parent / 'test_tours.py').read_text(encoding='utf-8')
        for nome in nomes:
            self.assertIn("'%s'" % nome, teste, "tour without a Python test: %s" % nome)
        # U17 also in the tours' sibling sources.
        self.assertNotIn('document.querySelector', fonte)
