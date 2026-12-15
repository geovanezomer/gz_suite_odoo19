# -*- coding: utf-8 -*-
"""Cooperativa: o que cobrou na conta de luz × a receita lançada dela (FIN-7, Q6).

O que estes testes protegem:

1. o cobrado vem das competências das UCs (a remessa), por mês da
   competência, na unidade da cooperativa ("Filial que atende");
2. o recebido é a receita LANÇADA (confirmada) com a cooperativa como
   parceiro — pelo cadastro ou pelo mesmo CNPJ — na unidade dela; rascunho,
   outra empresa e outro parceiro não entram;
3. cada linha leva ao documento (UC da competência, linha contábil);
4. multiempresa: quem só vê a unidade B não vê a receita da A.
"""
from datetime import date

from odoo import Command
from odoo.tests import TransactionCase, tagged
from odoo.tests.common import new_test_user


@tagged("post_install", "-at_install", "gz_repasse_cooperativa")
class TestCobradoRepassado(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unidade = cls.env.company
        cls.outra = cls.env["res.company"].create({"name": "Unidade B (coop)"})
        cls.coop = cls.env["res.partner"].create({
            "name": "Cooperativa Luz (teste)", "is_company": True,
            "is_convenio": True, "vat": "11.222.333/0001-81",
            "valor_mensalidade": 36.0, "valor_dependente": 36.0,
            "convenio_company_id": cls.unidade.id,
        })
        # O mesmo CNPJ em outro cadastro (o financeiro importou do extrato).
        cls.coop_financeiro = cls.env["res.partner"].create({
            "name": "COOP LUZ LTDA (extrato)", "is_company": True,
            "vat": "11222333000181",
        })
        cls.outro_parceiro = cls.env["res.partner"].create({
            "name": "Cliente qualquer (coop)", "is_company": True,
            "vat": "44.555.666/0001-81",
        })
        UC = cls.env["gz.clinica.uc"]
        cls.uc1 = UC.create({"numero": "100.200-1", "cooperativa_id": cls.coop.id})
        cls.uc2 = UC.create({"numero": "100.200-2", "cooperativa_id": cls.coop.id})
        Comp = cls.env["gz.clinica.uc.competencia"]
        for uc, comp, valor in ((cls.uc1, "2026-08", 72.0),
                                (cls.uc2, "2026-08", 36.0),
                                (cls.uc1, "2026-09", 72.0),
                                (cls.uc2, "09/2026", 36.0)):
            Comp.create({"uc_id": uc.id, "competencia": comp, "valor": valor})

        cls.conta_receita = cls.env["account.account"].search([
            ("account_type", "=", "income"),
            ("company_ids", "in", cls.unidade.id)], limit=1) \
            or cls.env["account.account"].create({
                "code": "GZRC301", "name": "Receita (coop)",
                "account_type": "income"})

    def _receita(self, parceiro, valor, dia, empresa=None, postar=True):
        """Na unidade: fatura ao parceiro ([RECN]). Na outra empresa (sem
        plano de contas no modelo de teste): lançamento de receita com o
        parceiro na linha, como a receita classificada do extrato ([RECR])."""
        empresa = empresa or self.unidade
        if empresa == self.unidade:
            move = self.env["account.move"].create({
                "move_type": "out_invoice", "partner_id": parceiro.id,
                "invoice_date": dia, "date": dia,
                "invoice_line_ids": [Command.create({
                    "name": "Repasse da cooperativa", "quantity": 1,
                    "price_unit": valor, "account_id": self.conta_receita.id,
                    "tax_ids": [Command.clear()]})],
            })
        else:
            Conta = self.env["account.account"].with_company(empresa)
            receita = Conta.create({
                "code": "GZRB%s" % empresa.id, "name": "Receita B (coop)",
                "account_type": "income", "company_ids": [empresa.id]})
            banco = Conta.create({
                "code": "GZBB%s" % empresa.id, "name": "Banco B (coop)",
                "account_type": "asset_current", "company_ids": [empresa.id]})
            diario = self.env["account.journal"].with_company(empresa).create({
                "name": "Diversos B (coop)", "code": "GZDB", "type": "general",
                "company_id": empresa.id})
            move = self.env["account.move"].with_company(empresa).create({
                "move_type": "entry", "journal_id": diario.id, "date": dia,
                "company_id": empresa.id,
                "line_ids": [
                    Command.create({"account_id": banco.id, "debit": valor,
                                    "partner_id": parceiro.id}),
                    Command.create({"account_id": receita.id, "credit": valor,
                                    "partner_id": parceiro.id}),
                ],
            })
        if postar:
            move.action_post()
        return move

    def _linhas(self, usuario=None):
        Modelo = self.env["gz.clinica.cooperativa.conferencia"]
        if usuario:
            Modelo = Modelo.with_user(usuario)
        return Modelo.search([("cooperativa_id", "=", self.coop.id)])

    @staticmethod
    def _no_mes(linhas, mes):
        return linhas.filtered(lambda l: l.mes == mes)

    # ══════════════════════════════════════════════════════════════════
    def test_cobrado_por_mes_da_competencia_na_unidade_da_cooperativa(self):
        linhas = self._linhas()
        agosto = self._no_mes(linhas, date(2026, 8, 1))
        setembro = self._no_mes(linhas, date(2026, 9, 1))
        self.assertAlmostEqual(sum(agosto.mapped("valor_cobrado")), 108.0)
        self.assertAlmostEqual(sum(setembro.mapped("valor_cobrado")), 108.0,
                               msg="'09/2026' e '2026-09' são o mesmo mês.")
        self.assertEqual(set(linhas.mapped("company_id").ids),
                         {self.unidade.id})
        self.assertEqual(set(agosto.mapped("uc_id").ids),
                         {self.uc1.id, self.uc2.id})

    def test_recebido_e_a_receita_lancada_da_cooperativa(self):
        fatura = self._receita(self.coop, 100.0, date(2026, 9, 10))
        self._receita(self.coop_financeiro, 8.0, date(2026, 9, 20))
        self._receita(self.coop, 500.0, date(2026, 9, 10), postar=False)
        self._receita(self.outro_parceiro, 900.0, date(2026, 9, 10))
        self._receita(self.coop, 700.0, date(2026, 9, 10), empresa=self.outra)

        linhas = self._linhas()
        setembro = self._no_mes(linhas, date(2026, 9, 1))
        self.assertAlmostEqual(sum(setembro.mapped("valor_recebido")), 108.0)
        self.assertAlmostEqual(sum(setembro.mapped("diferenca")), 0.0)
        agosto = self._no_mes(linhas, date(2026, 8, 1))
        self.assertAlmostEqual(sum(agosto.mapped("diferenca")), 108.0)
        # Cada linha da receita leva ao lançamento.
        recebidas = setembro.filtered("move_line_id")
        self.assertIn(fatura, recebidas.mapped("move_line_id.move_id"))
        self.assertEqual(set(recebidas.mapped("tipo")), {"recebido"})

    def test_cooperativa_sem_filial_soma_todas_as_unidades(self):
        self.coop.convenio_company_id = False
        self._receita(self.coop, 100.0, date(2026, 9, 10))
        self._receita(self.coop, 8.0, date(2026, 9, 10), empresa=self.outra)
        linhas = self._linhas().sudo()
        setembro = self._no_mes(linhas, date(2026, 9, 1))
        self.assertAlmostEqual(sum(setembro.mapped("valor_recebido")), 108.0)
        self.assertFalse(linhas.mapped("company_id"))

    def test_quem_so_ve_a_outra_unidade_nao_ve_a_receita(self):
        self._receita(self.coop, 100.0, date(2026, 9, 10))
        financeiro_b = new_test_user(
            self.env, login="fin_coop_b_d2",
            groups="base.group_user,account.group_account_readonly",
            company_id=self.outra.id, company_ids=[self.outra.id])
        self.assertFalse(self._linhas(financeiro_b).filtered("move_line_id"))
        financeiro_a = new_test_user(
            self.env, login="fin_coop_a_d2",
            groups="base.group_user,account.group_account_readonly",
            company_id=self.unidade.id, company_ids=[self.unidade.id])
        self.assertTrue(self._linhas(financeiro_a).filtered("move_line_id"))

    def test_menu_no_financeiro(self):
        acao = self.env.ref(
            "gz_clinica_repasse_cooperativa.action_cooperativa_conferencia")
        self.assertEqual(acao.res_model, "gz.clinica.cooperativa.conferencia")
        menu = self.env.ref(
            "gz_clinica_repasse_cooperativa.menu_cooperativa_conferencia")
        self.assertEqual(menu.parent_id, self.env.ref(
            "account.menu_finance_reports"))
