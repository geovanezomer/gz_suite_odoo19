# -*- coding: utf-8 -*-
"""FIN-4 + FIN-9 (avaliação da suíte de 11/11/2026; decisão do dono Q5: "fechamento trava tudo,
reversível; reabrir em ordem").

Antes: "Fechar competência" gravava só `sale_lock_date`/`purchase_lock_date`, que no Odoo 19 valem
só para diário de venda/compra (`account/models/company.py`, `_get_violated_lock_dates`). Extrato,
caixa da recepção, provisões e folha (diários bank/cash/general) seguiam aceitando data no mês
"fechado". E reabrir um mês do meio deixava os seguintes "fechados" na tela e destravados.

Agora: fechar grava também `fiscalyear_lock_date` (a trava global; reversível — só a
`hard_lock_date` não recua: `_validate_locks`), reabrir recua para o fim do mês anterior, e só se
reabre o ÚLTIMO mês fechado (em ordem). Empresa nova do teste (sem os dados da produção).
"""
from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install", "gz_fechamento_trava")
class TestTravaGlobal(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.company_data["company"]
        cls.Fechamento = cls.env["gz.fechamento.mes"]
        cls.banco = cls.company_data["default_journal_bank"]
        cls.diversos = cls.company_data["default_journal_misc"]

    def _mes(self, mes, ano=2026):
        return self.Fechamento.create({"ano": ano, "mes": str(mes), "company_id": self.empresa.id})

    def _diverso(self, dia):
        conta_a = self.company_data["default_account_revenue"]
        conta_b = self.company_data["default_account_expense"]
        return self.env["account.move"].create({
            "move_type": "entry", "journal_id": self.diversos.id, "date": dia,
            "line_ids": [Command.create({"account_id": conta_a.id, "debit": 10.0}),
                         Command.create({"account_id": conta_b.id, "credit": 10.0})]})

    def _linha_extrato(self, dia, valor=50.0):
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.banco.id, "date": dia, "payment_ref": "TED %s" % dia,
            "amount": valor})

    def _aceito_no_mes(self, criar, ultimo=date(2026, 3, 31)):
        """O lançamento ficou com data no mês fechado? No Odoo 19, lançar com data travada não
        estoura: `_post` muda a data para o primeiro dia aberto (`_get_accounting_date`); algumas
        vias recusam com UserError. Os dois são "não aceitou"."""
        try:
            with self.env.cr.savepoint():
                movimento = criar()
        except UserError:
            return False
        return movimento.date <= ultimo

    def _postar_diverso(self, dia):
        movimento = self._diverso(dia)
        movimento.action_post()
        return movimento

    # ── FIN-4 ──────────────────────────────────────────────────────────
    def test_fechar_grava_a_trava_global(self):
        marco = self._mes(3)
        marco.action_fechar()
        self.assertEqual(marco.state, "fechado")
        self.assertEqual(self.empresa.fiscalyear_lock_date, date(2026, 3, 31))
        self.assertEqual(self.empresa.sale_lock_date, date(2026, 3, 31))
        self.assertEqual(self.empresa.purchase_lock_date, date(2026, 3, 31))
        self.assertFalse(self.empresa.hard_lock_date, "nunca a irreversível")

    def test_mes_fechado_recusa_diversos_e_extrato(self):
        self.assertTrue(self._aceito_no_mes(lambda: self._postar_diverso(date(2026, 3, 15))),
                        "antes de fechar, aceita")
        self._mes(3).action_fechar()
        self.assertFalse(self._aceito_no_mes(lambda: self._postar_diverso(date(2026, 3, 16))),
                         "diário de diversos (general)")
        self.assertFalse(self._aceito_no_mes(
            lambda: self._linha_extrato(date(2026, 3, 16)).move_id), "extrato (bank)")
        # o mês seguinte segue aberto
        self.assertEqual(self._postar_diverso(date(2026, 4, 2)).date, date(2026, 4, 2))

    def test_reabrir_desfaz_a_trava(self):
        marco = self._mes(3)
        marco.action_fechar()
        marco.action_reabrir()
        self.assertEqual(marco.state, "aberto")
        self.assertFalse(self.empresa.fiscalyear_lock_date)
        self.assertFalse(self.empresa.sale_lock_date)
        self.assertTrue(self._aceito_no_mes(lambda: self._postar_diverso(date(2026, 3, 15))))

    def test_extrato_aberto_de_mes_anterior_impede_fechar_com_motivo(self):
        """O Odoo recusa a trava global com extrato não conciliado até a data (`_validate_locks`):
        o checklist mostra isso antes, como bloqueante, em vez de um erro técnico."""
        self._linha_extrato(date(2026, 1, 10))
        marco = self._mes(3)
        with self.assertRaisesRegex(UserError, "meses anteriores"):
            marco.action_fechar()
        self.assertNotEqual(marco.state, "fechado")
        self.assertFalse(self.empresa.fiscalyear_lock_date)

    # ── FIN-9 ──────────────────────────────────────────────────────────
    def test_reabrir_em_ordem(self):
        agosto, setembro = self._mes(8), self._mes(9)
        agosto.action_fechar()
        setembro.action_fechar()
        self.assertEqual(self.empresa.fiscalyear_lock_date, date(2026, 9, 30))
        with self.assertRaisesRegex(UserError, "Setembro/2026"):
            agosto.action_reabrir()
        self.assertEqual(agosto.state, "fechado")
        self.assertEqual(self.empresa.fiscalyear_lock_date, date(2026, 9, 30))
        setembro.action_reabrir()
        self.assertEqual(self.empresa.fiscalyear_lock_date, date(2026, 8, 31))
        agosto.action_reabrir()
        self.assertFalse(self.empresa.fiscalyear_lock_date)

    def test_reabrir_outubro_volta_a_setembro(self):
        """O mês é texto ("9", "10"): comparado como texto, "9" > "10" e reabrir outubro achava
        que não havia mês fechado antes — destravava setembro."""
        setembro, outubro = self._mes(9), self._mes(10)
        setembro.action_fechar()
        outubro.action_fechar()
        outubro.action_reabrir()
        self.assertEqual(self.empresa.fiscalyear_lock_date, date(2026, 9, 30))
        self.assertEqual(setembro.state, "fechado")

    def test_fechar_e_reabrir_pedem_o_contador(self):
        """A trava é da empresa inteira: fechar/reabrir é do grupo "Contador/Administrador"
        (`account.group_account_manager`) — o mesmo que o assistente nativo das datas exige."""
        faturista = new_test_user(
            self.env, login="lote_c_faturista", groups="account.group_account_invoice",
            company_id=self.empresa.id, company_ids=[Command.set(self.empresa.ids)])
        marco = self._mes(3)
        with self.assertRaises(UserError):
            marco.with_user(faturista).action_fechar()
        self.assertNotEqual(marco.state, "fechado")
        marco.action_fechar()
        with self.assertRaises(UserError):
            marco.with_user(faturista).action_reabrir()
        self.assertEqual(marco.state, "fechado")

    # ── migração 19.0.7.0.0: os meses já fechados antes desta versão ────────
    def test_migracao_trava_o_ultimo_mes_ja_fechado(self):
        """Antes desta versão o fechamento gravava só venda/compra: a atualização grava a trava
        global até o fim do último mês fechado de cada empresa."""
        julho, agosto = self._mes(7), self._mes(8)
        (julho | agosto).write({"state": "fechado"})        # como ficou na versão antiga
        self.assertFalse(self.empresa.fiscalyear_lock_date)
        self.Fechamento._gz_travar_fechados_existentes()
        self.assertEqual(self.empresa.fiscalyear_lock_date, date(2026, 8, 31))

    def test_migracao_nao_quebra_com_extrato_aberto(self):
        """Com extrato não conciliado no período o Odoo recusa a trava: a atualização segue, a
        empresa fica sem a trava global e a competência ganha a nota do que fazer."""
        self._linha_extrato(date(2026, 8, 10))
        agosto = self._mes(8)
        agosto.write({"state": "fechado"})
        antes = len(agosto.message_ids)
        self.Fechamento._gz_travar_fechados_existentes()
        self.assertFalse(self.empresa.fiscalyear_lock_date)
        self.assertGreater(len(agosto.message_ids), antes)
        self.assertIn("não foi gravada", agosto.message_ids[0].body)
