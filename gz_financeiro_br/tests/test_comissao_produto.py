# -*- coding: utf-8 -*-
"""O produto padrão da liquidação de comissão.

O assistente do OCA exige `product_id` e não sugere nenhum. Sem
default, o operador escolhe da lista na primeira liquidação e o
repasse ao médico vai para a conta de qualquer produto clicado — erro
silencioso, que só aparece no balancete do mês seguinte.
"""
from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged("post_install", "-at_install", "gz_comissao")
class TestComissaoProduto(TransactionCase):

    def test_produto_de_comissao_existe(self):
        produto = self.env.ref(
            "gz_financeiro_br.product_comissao_medica",
            raise_if_not_found=False)
        self.assertTrue(produto, "o produto de comissão não foi criado")
        self.assertEqual(produto.type, "service")

    def test_produto_e_de_compra_nao_de_venda(self):
        """A liquidação gera fatura de FORNECEDOR — quem recebe é o médico."""
        produto = self.env.ref("gz_financeiro_br.product_comissao_medica")
        self.assertTrue(produto.purchase_ok)
        self.assertFalse(
            produto.sale_ok,
            "ninguém vende comissão ao paciente; sale_ok poluiria a "
            "lista de produtos faturáveis")

    def test_assistente_sugere_o_produto(self):
        """O default é o que impede a escolha errada."""
        produto = self.env.ref("gz_financeiro_br.product_comissao_medica")
        if not produto.product_variant_id:
            self.skipTest("o produto de comissão está ARQUIVADO nesta base: "
                          "reative-o em Vendas → Produtos (26/09/2026)")
        valores = self.env["commission.make.invoice"].default_get(
            ["product_id", "journal_id"])
        self.assertEqual(
            valores.get("product_id"),
            produto.product_variant_id.id,
            "o assistente deveria vir com o produto de comissão")

    def test_sem_o_produto_o_assistente_nao_quebra(self):
        """Se alguém apagar o produto, volta ao comportamento antigo.

        `ref(..., raise_if_not_found=False)` — campo vazio é ruim, mas
        assistente que estoura é pior.
        """
        produto = self.env.ref("gz_financeiro_br.product_comissao_medica")
        dado = self.env["ir.model.data"].search([
            ("module", "=", "gz_financeiro_br"),
            ("name", "=", "product_comissao_medica")])
        dado.unlink()
        valores = self.env["commission.make.invoice"].default_get(
            ["product_id"])
        self.assertNotIn("product_id", valores)
        self.assertTrue(produto.exists(), "o produto em si continua lá")
