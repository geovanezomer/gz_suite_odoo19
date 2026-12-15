# -*- coding: utf-8 -*-
from odoo.modules.module import get_manifest
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestInstalacao(TransactionCase):
    """The skeleton installs on its own and exposes groups, menu and action."""

    def test_grupos_existem_com_privilegio(self):
        privilegio = self.env.ref('gz_conciliacao.res_groups_privilege_gzc')
        operador = self.env.ref('gz_conciliacao.group_gzc_operador')
        gestor = self.env.ref('gz_conciliacao.group_gzc_gestor')
        self.assertEqual(privilegio._name, 'res.groups.privilege')
        self.assertEqual(operador.privilege_id, privilegio)
        self.assertEqual(gestor.privilege_id, privilegio)
        self.assertEqual(privilegio.group_ids, operador | gestor)

    def test_operador_implica_basico_e_leitura(self):
        """V1: reconciling needs to read entries, open items and journals."""
        operador = self.env.ref('gz_conciliacao.group_gzc_operador')
        basico = self.env.ref('account.group_account_basic')
        leitura = self.env.ref('account.group_account_readonly')
        self.assertEqual(operador.implied_ids, basico | leitura)
        self.assertIn(basico, operador.all_implied_ids)
        self.assertIn(leitura, operador.all_implied_ids)

    def test_gestor_implica_operador(self):
        operador = self.env.ref('gz_conciliacao.group_gzc_operador')
        gestor = self.env.ref('gz_conciliacao.group_gzc_gestor')
        self.assertIn(operador, gestor.implied_ids)
        self.assertIn(self.env.ref('account.group_account_basic'), gestor.all_implied_ids)

    def test_system_nao_implica_gestor(self):
        """decisao_admin §2.6: no automatic implication from base.group_system."""
        sistema = self.env.ref('base.group_system')
        operador = self.env.ref('gz_conciliacao.group_gzc_operador')
        gestor = self.env.ref('gz_conciliacao.group_gzc_gestor')
        self.assertNotIn(gestor, sistema.all_implied_ids)
        self.assertNotIn(operador, sistema.all_implied_ids)

    def test_action_client(self):
        action = self.env.ref('gz_conciliacao.conciliar')
        self.assertEqual(action._name, 'ir.actions.client')
        self.assertEqual(action.tag, 'gz_conciliacao.conciliar')
        self.assertEqual(action.path, 'conciliar')

    def test_menu_conciliar(self):
        """V1: directly under the app root, before "Accounting" (sequence 4)."""
        menu = self.env.ref('gz_conciliacao.menu_gzc_conciliar')
        self.assertEqual(menu.parent_id, self.env.ref('account.menu_finance'))
        self.assertEqual(menu.sequence, 3)
        self.assertLess(menu.sequence, self.env.ref('account.menu_finance_entries').sequence)
        self.assertEqual(menu.action, self.env.ref('gz_conciliacao.conciliar'))
        self.assertEqual(menu.group_ids, self.env.ref('gz_conciliacao.group_gzc_operador'))

    def test_menu_configuracao_so_gestor(self):
        menu = self.env.ref('gz_conciliacao.menu_gzc_config')
        self.assertEqual(menu.parent_id, self.env.ref('account.menu_finance_configuration'))
        self.assertEqual(menu.group_ids, self.env.ref('gz_conciliacao.group_gzc_gestor'))

    def test_manifesto_independente_da_suite(self):
        """gz_conciliacao must not depend on the suite or the kit (bridges do)."""
        manifesto = get_manifest('gz_conciliacao')
        self.assertTrue(manifesto, "manifest not found")
        depends = set(manifesto['depends'])
        self.assertEqual(depends, {'account', 'mail', 'web'})
        for proibido in ('gz_financeiro_br', 'gz_mcp', 'base_accounting_kit'):
            self.assertNotIn(proibido, depends)
        self.assertFalse(manifesto.get('auto_install'))
        self.assertFalse(manifesto.get('application'))
        self.assertEqual(manifesto.get('license'), 'LGPL-3')
