# -*- coding: utf-8 -*-
from lxml import etree

from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.gz_conciliacao_kit import hooks

INVISIVEL = ('1', 'True', 'true')


@tagged('post_install', '-at_install')
class TestPonteKit(AccountTestInvoicingCommon):
    """U1: with base_accounting_kit installed there is one single entry point
    to reconcile (gz_conciliacao.conciliar)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.banco = cls.company_data['default_journal_bank']
        cls.caixa = cls.company_data['default_journal_cash']

    # ------------------------------------------------------------ entry point
    def test_action_do_diario_abre_client_action_nova(self):
        for diario in (self.banco, self.caixa):
            acao = diario.action_open_reconcile()
            self.assertEqual(acao['type'], 'ir.actions.client')
            self.assertEqual(acao['tag'], 'gz_conciliacao.conciliar')
            self.assertEqual(acao['params']['journal_ids'], [diario.id])
            self.assertEqual(acao['params']['company_ids'], [diario.company_id.id])

    def test_diario_de_venda_mantem_itens_em_aberto(self):
        """Not bank reconciliation: the kit behaviour is kept."""
        acao = self.company_data['default_journal_sale'].action_open_reconcile()
        self.assertEqual(acao['type'], 'ir.actions.act_window')
        self.assertEqual(acao['res_model'], 'account.move.line')

    # ------------------------------------------------------------------ views
    def _botoes(self, arch, nome):
        return etree.fromstring(arch).xpath(f"//div[@name='bank_cash_buttons']//button[@name='{nome}']")

    def test_painel_sem_botoes_do_kit_visiveis(self):
        painel = self.env.ref('account.account_journal_dashboard_kanban_view')
        combinada = painel._get_combined_arch()
        arch = etree.tostring(combinada, encoding='unicode')
        for nome in ('action_open_reconcile', 'action_import_wizard'):
            botoes = self._botoes(arch, nome)
            # The kit view is really applied (otherwise the test proves nothing)...
            self.assertTrue(botoes, f"kit button {nome} not found in the combined arch")
            # ...and every copy of its button is hidden.
            for botao in botoes:
                self.assertIn(botao.get('invisible'), INVISIVEL, nome)
        # What the client receives: nothing of the kit visible.
        arch_cliente = self.env['account.journal'].get_view(painel.id, 'kanban')['arch']
        for nome in ('action_open_reconcile', 'action_import_wizard'):
            for botao in self._botoes(arch_cliente, nome):
                self.assertIn(botao.get('invisible'), INVISIVEL, nome)

    def test_kanban_do_kit_sem_add_a_transaction(self):
        vista = self.env.ref('base_accounting_kit.account_bank_statement_line_view_kanban')
        kanban = vista._get_combined_arch()
        self.assertEqual(kanban.tag, 'kanban')
        self.assertFalse(kanban.get('on_create'))
        self.assertEqual(kanban.get('create'), '0')

    def test_lista_do_kit_sem_auto_reconcile(self):
        vista = self.env.ref('base_accounting_kit.view_bank_statement_line_tree')
        botoes = vista._get_combined_arch().xpath("//header/button[@name='action_auto_reconcile']")
        self.assertTrue(botoes)
        for botao in botoes:
            self.assertIn(botao.get('invisible'), INVISIVEL)

    # ------------------------------------------------------------------- cron
    def test_cron_do_kit_inativo(self):
        cron = self.env.ref('base_accounting_kit.ir_cron_bank_auto_reconcile')
        self.assertFalse(cron.active)
        self.assertIn(cron, hooks._crons_do_kit(self.env))

    def test_hook_desativa_cron_ativo_e_desinstalacao_restaura(self):
        cron = self.env.ref('base_accounting_kit.ir_cron_bank_auto_reconcile')
        param = self.env['ir.config_parameter'].sudo()
        param.set_param(hooks.PARAM_ESTADO, False)
        cron.active = True
        hooks.post_init_hook(self.env)
        self.assertFalse(cron.active)
        self.assertEqual(param.get_param(hooks.PARAM_ESTADO), str(cron.id))
        hooks.uninstall_hook(self.env)
        self.assertTrue(cron.active)
        self.assertFalse(param.get_param(hooks.PARAM_ESTADO))

    def test_desinstalacao_nao_liga_cron_que_ja_estava_inativo(self):
        cron = self.env.ref('base_accounting_kit.ir_cron_bank_auto_reconcile')
        self.env['ir.config_parameter'].sudo().set_param(hooks.PARAM_ESTADO, False)
        cron.active = False
        hooks.post_init_hook(self.env)
        hooks.uninstall_hook(self.env)
        self.assertFalse(cron.active)

    # ---------------------------------------------------------------- no-op
    def test_no_op_nao_concilia_nada(self):
        fatura = self.init_invoice('out_invoice', partner=self.partner_a, amounts=[100.0], post=True)
        linha = self.env['account.bank.statement.line'].create({
            'journal_id': self.banco.id,
            'date': fatura.invoice_date,
            'payment_ref': 'PIX',
            'partner_id': self.partner_a.id,
            'amount': fatura.amount_total,
        })
        # Precondition: the kit WOULD reconcile this line (unique partner + amount match).
        proposta = linha._get_reconcile_proposal()
        self.assertEqual(proposta.get('move_line'), fatura.line_ids.filtered(
            lambda l: l.account_id.account_type == 'asset_receivable'))

        # Cron: whichever _cron_auto_reconcile wins the MRO (gz_financeiro_br
        # overrides it without super()), nothing gets reconciled.
        self.env['account.bank.statement.line']._cron_auto_reconcile()
        self.assertFalse(linha.is_reconciled)
        # "Auto-Reconcile" list button.
        with self.assertLogs('odoo.addons.gz_conciliacao_kit', level='INFO') as log:
            linha.action_auto_reconcile()
        self.assertEqual(len(log.output), 1)
        self.assertIn(str(linha.id), log.output[0])
        self.assertFalse(linha._auto_reconcile())
        self.assertFalse(linha.is_reconciled)
        self.assertEqual(fatura.payment_state, 'not_paid')
