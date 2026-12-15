# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_adesao")
class TestFerramentasAutoatendimento(TransactionCase):

    def test_registradas_com_consentimento_certo(self):
        Tool = self.env["ai.tool"]
        for nome, consentimento in (("autoatendimento_listar", False), ("autoatendimento_detalhe", False),
                                    ("autoatendimento_cancelar", True),
                                    ("interesse_cidades", False)):
            tool = Tool.search([("name", "=", nome)])
            self.assertEqual(len(tool), 1, nome)
            self.assertEqual(tool.requires_user_consent, consentimento, nome)

    def test_interesse_agrupa_por_cidade(self):
        Interesse = self.env["gz.clinica.adesao.interesse"]
        for nome in ("Ana", "Bia"):
            Interesse.create({"nome": nome, "telefone": "48999990000", "cidade": "criciúma"})
        r = self.env["ai.tool"]._gz_interesse_cidades({"com_contatos": True})
        cidade = [c for c in r["cidades"] if c["cidade"] == "Criciúma"][0]
        self.assertEqual(cidade["interessados"], 2)
        self.assertEqual(len(cidade["ultimos"]), 2)

    def test_aprovar_nao_existe_no_mcp(self):
        self.assertFalse(self.env["ai.tool"].search([("name", "=", "autoatendimento_concluir")]))

    def test_listar_mascara_o_cpf(self):
        adesao = self.env["gz.clinica.adesao"].create({"cpf": "52998224725", "estado": "concluida"})
        r = self.env["ai.tool"]._gz_autoatendimento_listar({"situacao": "concluidas"})
        linha = [x for x in r["solicitacoes"] if x["id"] == adesao.id][0]
        self.assertEqual(linha["cpf"], "***.982.247-**")
