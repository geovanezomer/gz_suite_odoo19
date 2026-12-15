# -*- coding: utf-8 -*-
"""Carga inicial da memória, a partir da leitura das notas.

**O problema do ovo e da galinha.** A memória aprende no `_post` da
fatura. A base tem 892 notas recebidas e zero lançadas — não há de onde
aprender, e a sugestão nunca aparece.

A carga quebra o ciclo com o que a leitura das notas mostrou: onze
fornecedores respondendo por quase todo o volume, cada um com destino
contábil evidente para quem conhece a operação.
"""
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_mcp.models.gz_carga_memoria import CARGA_INICIAL


@tagged("post_install", "-at_install", "gz_carga_memoria")
class TestCargaMemoria(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Tool = cls.env["ai.tool"]

    def _rodar(self, **params):
        tool = self.Tool.search(
            [("name", "=", "memoria_carga_inicial")], limit=1)
        self.assertTrue(tool, "ferramenta não registrada")
        return tool._gz_memoria_carga_inicial(params)

    # ── O mapa ───────────────────────────────────────────────────────

    def test_mapa_nao_tem_cnpj_repetido(self):
        """Dois destinos para o mesmo CNPJ seria ambiguidade silenciosa."""
        cnpjs = [c for c, _n, _a, _m in CARGA_INICIAL]
        duplicados = sorted({c for c in cnpjs if cnpjs.count(c) > 1})
        self.assertFalse(duplicados, "CNPJ repetido: %s" % duplicados)

    def test_cnpjs_tem_14_digitos(self):
        """CNPJ mal digitado nunca casaria com o cadastro, em silêncio."""
        for cnpj, nome, _a, _m in CARGA_INICIAL:
            self.assertEqual(
                len(cnpj), 14, "%s: CNPJ com %s dígitos" % (nome, len(cnpj)))
            self.assertTrue(cnpj.isdigit(), "%s: CNPJ não numérico" % nome)

    def test_todas_as_contas_existem(self):
        """Conta inexistente faz o fornecedor ser pulado em silêncio."""
        Conta = self.env["account.account"]
        faltando = []
        for _c, nome, codigo, _m in CARGA_INICIAL:
            if not Conta.search([("code", "=", codigo)], limit=1):
                faltando.append("%s -> %s" % (nome, codigo))
        self.assertFalse(
            faltando,
            "contas do mapa que não existem no plano: %s" % faltando)

    def test_reforma_vai_para_o_ativo(self):
        """**A decisão que mais muda o resultado.**

        Drywall, material de construção e instalação elétrica em imóvel
        ALUGADO são benfeitoria: ficam no ativo e depreciam ao longo da
        locação, em vez de reduzir o lucro de uma vez.
        """
        Conta = self.env["account.account"]
        for cnpj, nome, codigo, _m in CARGA_INICIAL:
            if nome in ("Crissil Drywall", "Maderonchi",
                        "Casa do Eletricista"):
                conta = Conta.search([("code", "=", codigo)], limit=1)
                if conta:
                    self.assertEqual(
                        conta.account_type, "asset_fixed",
                        "%s deveria ir para o imobilizado" % nome)

    def test_suprimento_clinico_e_custo_direto(self):
        """Resina e anestésico entram na margem do procedimento.

        Se fossem despesa administrativa, a margem bruta do
        atendimento apareceria maior do que é.
        """
        Conta = self.env["account.account"]
        for _c, nome, codigo, _m in CARGA_INICIAL:
            if nome == "Dental Brasil":
                conta = Conta.search([("code", "=", codigo)], limit=1)
                if conta:
                    self.assertEqual(
                        conta.account_type, "expense_direct_cost")

    # ── O ensaio ─────────────────────────────────────────────────────

    def test_sem_aplicar_nada_e_gravado(self):
        """Ler antes de gravar é barato; desfazer 892 notas não é."""
        Memoria = self.env["gz.conta.memoria"]
        antes = Memoria.search_count([])
        resultado = self._rodar()
        self.assertFalse(resultado["aplicado"])
        self.assertEqual(resultado["registros_gravados"], 0)
        self.assertEqual(Memoria.search_count([]), antes)

    def test_ensaio_relata_quem_falta_cadastrar(self):
        """A memória é POR PARCEIRO — sem cadastro não há onde gravar.

        Dizer quais faltam é o que transforma o resultado em ação.
        """
        resultado = self._rodar()
        if resultado.get("sem_cadastro"):
            self.assertIn("aviso_cadastro", resultado)
            self.assertIn("cadastrados", resultado["aviso_cadastro"])

    def test_aplicar_grava_com_origem_manual(self):
        """`origem` distingue carga de aprendizado.

        Importa ao auditar por que uma sugestão apareceu.
        """
        resultado = self._rodar(aplicar=True)
        if not resultado["registros_gravados"]:
            self.skipTest("nenhum fornecedor do mapa está cadastrado")
        Memoria = self.env["gz.conta.memoria"]
        manuais = Memoria.search([("origem", "=", "manual")])
        self.assertTrue(manuais)

    def test_carga_nasce_confiavel(self):
        """Carga com ocorrência 1 seria inútil.

        A memória só sugere acima de três — e esperar que alguém lance
        duas notas à mão é exatamente o que esta carga evita.
        """
        resultado = self._rodar(aplicar=True)
        if not resultado["registros_gravados"]:
            self.skipTest("nenhum fornecedor do mapa está cadastrado")
        Memoria = self.env["gz.conta.memoria"]
        for registro in Memoria.search([("origem", "=", "manual")]):
            self.assertGreaterEqual(registro.ocorrencias, 3)
            self.assertTrue(
                registro.confiavel,
                "a carga precisa nascer confiável para sugerir")
