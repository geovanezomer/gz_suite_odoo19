# -*- coding: utf-8 -*-
"""A11 (09/10/2026): relatorio_gerencial aceita várias empresas.

O schema sempre prometeu company_ids ("várias geram a coluna Grupo"), mas
o resolvedor recusava porque a ferramenta não estava na lista das que
podem ler em mais de uma empresa. Ela só lê.

Rodar: --test-tags gz_mcp_relatorio
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_mcp_relatorio")
class TestRelatorioMultiempresa(TransactionCase):

    def test_company_ids_aceito(self):
        ferramenta = self.env.ref("gz_mcp.tool_relatorio_gerencial")
        empresas = ferramenta._gz_resolver_empresas(
            {"company_ids": [self.env.company.id]})
        self.assertEqual(empresas, self.env.company)

    def test_ferramenta_que_escreve_continua_recusando(self):
        from odoo.exceptions import UserError
        ferramenta = self.env["ai.tool"].search(
            [("name", "=", "extrato_lancar")], limit=1)
        if not ferramenta:
            self.skipTest("extrato_lancar não cadastrada")
        with self.assertRaises(UserError):
            ferramenta._gz_resolver_empresas(
                {"company_ids": [self.env.company.id]})
