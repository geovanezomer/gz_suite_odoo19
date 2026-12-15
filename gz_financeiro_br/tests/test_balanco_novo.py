# -*- coding: utf-8 -*-
"""Balanço Patrimonial Novo (21/09/2026)."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_financeiro_br")
class TestBalancoNovo(TransactionCase):

    def setUp(self):
        super().setUp()
        self.raiz = self.env.ref("gz_financeiro_br.gz_balanco_raiz")

    def test_toda_conta_patrimonial_em_um_no_so(self):
        """Nenhuma conta de ativo, passivo ou PL some; nenhuma conta dobra."""
        self.raiz._gz_sincronizar_prefixos()
        vistas = {}
        for no in self.raiz._gz_arvore().filtered("gz_prefixos"):
            for c in no.account_ids:
                self.assertNotIn(c.id, vistas,
                                 "%s em dois nós" % c.display_name)
                vistas[c.id] = no.name
        emp = self.env.company
        patrimoniais = self.env["account.account"].with_company(emp).search(
            ["|", "|", ("code", "=like", "1%"), ("code", "=like", "2%"),
             ("code", "=", "999999")])
        self.assertFalse(set(patrimoniais.ids) - set(vistas),
                         "conta patrimonial fora da árvore")

    def test_conta_nova_entra_sozinha(self):
        c = self.env["account.account"].with_company(self.env.company).create(
            {"code": "1.01.02.03.99", "name": "Teste",
             "account_type": "asset_current"})
        self.raiz._gz_sincronizar_prefixos()
        self.assertIn(c, self.env.ref(
            "gz_financeiro_br.gz_balanco_trib_rec").account_ids)

    def test_mutuo_nao_cai_em_tributos(self):
        """1.01.02.03.92 é mútuo, mesmo morando no grupo de tributos."""
        self.raiz._gz_sincronizar_prefixos()
        codigos = self.env.ref("gz_financeiro_br.gz_balanco_trib_rec") \
            .account_ids.with_company(self.env.company).mapped("code")
        self.assertNotIn("1.01.02.03.92", codigos)

    def test_resultado_vem_da_dre_ifrs18(self):
        no = self.env.ref("gz_financeiro_br.gz_balanco_resultado")
        self.assertEqual(no.account_report_id,
                         self.env.ref("gz_financeiro_br.gz_dre_ifrs18_raiz"))

    def test_menus_antigos_desativados_e_novos_ativos(self):
        for xid in ("base_accounting_kit.account_financial_reports_profit_loss",
                    "base_accounting_kit._account_financial_reports_balance_sheet",
                    "base_accounting_kit.menu_account_cash_flow_report"):
            self.assertFalse(self.env.ref(xid).active, xid)
        for xid in ("gz_financeiro_br.menu_gz_balanco_novo",
                    "gz_financeiro_br.menu_gz_dre_ifrs18"):
            self.assertTrue(self.env.ref(xid).active, xid)
        self.assertEqual(self.env.ref(
            "gz_financeiro_br.menu_gz_balanco_novo").name,
            "Balanço Patrimonial Novo")

    def test_balanco_fecha_pelo_mcp(self):
        """A raiz é a conferência: Ativo − (Passivo + PL) = 0."""
        tool = self.env["ai.tool"] if "ai.tool" in self.env else None
        if tool is None or not hasattr(tool, "_gz_relatorio_contabil"):
            self.skipTest("gz_mcp não instalado")
        r = tool._gz_relatorio_contabil({"relatorio": "balanco",
                                         "company_id": self.env.company.id})
        conf = [l for l in r["linhas"] if "Conferência" in l["conta"]]
        self.assertTrue(conf, "o MCP tem de entregar o BALANÇO, não a DRE")
        self.assertAlmostEqual(conf[0]["saldo"], 0.0, 2)
