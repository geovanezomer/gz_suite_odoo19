# -*- coding: utf-8 -*-
"""B2 (0811r): diários, contas, produtos, impostos e comissão — o que falta configurar no
financeiro mora aqui (antes era do gz_mcp)."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_pendencias")
class TestPendenciasFinanceiro(TransactionCase):

    def test_diario_sem_conta_padrao_aponta_os_diarios(self):
        empresa = self.env.company
        diario = self.env["account.journal"].create({
            "name": "Compras sem conta (B2 fin)", "code": "CB2F",
            "type": "purchase", "company_id": empresa.id})
        diario.default_account_id = False
        itens = [i for i in empresa._gz_pendencias_lista()
                 if "Compras sem conta (B2 fin)" in i["texto"]]
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0]["gravidade"], "atrapalha")
        self.assertEqual(itens[0]["acao"], "account.action_account_journal_form")

    def test_empresa_nova_sem_diario_de_venda_impede(self):
        nova = self.env["res.company"].create({"name": "Sem diário (B2)"})
        chaves = {i["chave"]: i for i in nova._gz_pendencias_lista()}
        self.assertEqual(chaves["financeiro.diario_sale"]["gravidade"], "impede")
