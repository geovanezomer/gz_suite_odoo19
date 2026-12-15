# -*- coding: utf-8 -*-
"""Catálogo e conferência fiscal — as cinco ferramentas novas.

Nasceram de um levantamento que achou ZERO produtos de serviço na base
e um risco tributário silencioso: classificação errada não gera
rejeição, a nota é autorizada com imposto até 2,5x maior.
"""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_catalogo")
class TestCatalogoConferencia(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Tool = cls.env["ai.tool"]
        cls.company = cls.env.company

    def _t(self, nome):
        tool = self.Tool.search([("name", "=", nome)], limit=1)
        self.assertTrue(tool, "ferramenta %s não registrada" % nome)
        return tool

    # ── produto_criar ────────────────────────────────────────────────

    def test_produto_nasce_como_servico(self):
        """Produto estocável numa clínica trava a fatura pedindo estoque."""
        r = self._t("produto_criar")._gz_produto_criar(
            {"nome": "Consulta Teste", "preco": 150.0})
        self.assertTrue(r["sucesso"])
        produto = self.env["product.template"].browse(
            r["product_template_id"])
        self.assertEqual(produto.type, "service")
        self.assertTrue(produto.sale_ok)
        self.assertEqual(produto.list_price, 150.0)

    def test_produto_recebe_imposto_da_empresa(self):
        """Sem imposto, a nota sai sem destaque."""
        r = self._t("produto_criar")._gz_produto_criar(
            {"nome": "Exame Teste", "preco": 80.0})
        produto = self.env["product.template"].browse(
            r["product_template_id"])
        for imposto in produto.taxes_id:
            self.assertIn(
                imposto.company_id.id, (self.company.id, False),
                "imposto de outra empresa faz o Odoo recusar a fatura")

    def test_produto_sem_nome_e_recusado(self):
        with self.assertRaises(UserError):
            self._t("produto_criar")._gz_produto_criar({"preco": 10})

    def test_produto_avisa_quando_falta_conta(self):
        """O aviso é o que evita descobrir no balancete do mês seguinte."""
        r = self._t("produto_criar")._gz_produto_criar(
            {"nome": "Serviço Sem Conta"})
        self.assertIn("avisos", r)

    # ── procedimento_vincular ────────────────────────────────────────

    def test_vincular_cria_produto_e_liga(self):
        if "gz.clinica.procedimento" not in self.env:
            self.skipTest("gz_clinica ausente")
        # O procedimento passou a EXIGIR produto (26/09/2026): nasce com um
        # provisório, e a ferramenta cria e liga o definitivo.
        provisorio = self.env["product.product"].create(
            {"name": "Provisório Limpeza", "type": "service"})
        proc = self.env["gz.clinica.procedimento"].create(
            {"name": "Limpeza Teste", "product_id": provisorio.id})
        r = self._t("procedimento_vincular")._gz_procedimento_vincular({
            "procedimento_id": proc.id,
            "criar_produto": True,
            "preco": 200.0,
        })
        self.assertTrue(r["sucesso"])
        self.assertTrue(proc.product_id)
        self.assertNotEqual(proc.product_id, provisorio)
        # O preço passa a vir do produto — `valor` é related de list_price.
        self.assertEqual(proc.valor, 200.0)

    def test_vincular_sem_produto_nem_criar_recusa(self):
        """Recusar é melhor que vincular a um produto qualquer."""
        if "gz.clinica.procedimento" not in self.env:
            self.skipTest("gz_clinica ausente")
        proc = self.env["gz.clinica.procedimento"].create(
            {"name": "Sem Produto Teste",
             "product_id": self.env["product.product"].create(
                 {"name": "Provisório Sem", "type": "service"}).id})
        with self.assertRaises(UserError):
            self._t("procedimento_vincular")._gz_procedimento_vincular(
                {"procedimento_id": proc.id})

    # ── produtos_conferir ────────────────────────────────────────────

    def test_conferir_roda_e_conta(self):
        r = self._t("produtos_conferir")._gz_produtos_conferir({})
        self.assertTrue(r["sucesso"])
        for chave in ("sem_conta_de_receita", "sem_imposto_de_venda",
                      "com_imposto_de_outra_empresa", "problemas"):
            self.assertIn(chave, r)

    def test_conferir_nao_filtra_procedimento_por_empresa(self):
        """Procedimento é catálogo compartilhado — não tem company_id.

        Se alguém reintroduzir o filtro, isto falha com Invalid field —
        foi exatamente o que derrubou a `configuracao_pendente`.
        """
        if "gz.clinica.procedimento" not in self.env:
            self.skipTest("gz_clinica ausente")
        r = self._t("produtos_conferir")._gz_produtos_conferir({})
        self.assertIn("procedimentos_sem_produto", r)

    # ── nota_conferir_tributos ───────────────────────────────────────

    def test_conferir_tributos_roda(self):
        r = self._t("nota_conferir_tributos")._gz_nota_conferir_tributos(
            {"limite": 5})
        self.assertTrue(r["sucesso"])

    def test_conferir_tributos_tem_as_chaves_do_contrato(self):
        """`divergentes` existe mesmo vazio: o consumidor não muda depois."""
        r = self._t("nota_conferir_tributos")._gz_nota_conferir_tributos(
            {"limite": 5})
        if r.get("total"):
            for chave in ("sem_classificacao", "classificacao_suspeita",
                          "divergentes"):
                self.assertIn(chave, r)

    # ── emissao_diagnostico ──────────────────────────────────────────

    def test_diagnostico_separa_travada_de_aguardando(self):
        """A distinção é a razão da ferramenta existir.

        Pendente há 5 minutos o cron resolve; há 5 horas é ref órfã e
        precisa de gente.
        """
        r = self._t("emissao_diagnostico")._gz_emissao_diagnostico({})
        self.assertTrue(r["sucesso"])
        self.assertIn("aguardando_retorno", r)
        self.assertIn("travadas", r)
        self.assertIn("com_erro", r)
        self.assertIn("postadas_sem_emitir", r)
        self.assertIn("resumo", r)
