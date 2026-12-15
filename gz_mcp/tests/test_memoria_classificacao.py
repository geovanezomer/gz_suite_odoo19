# -*- coding: utf-8 -*-
"""Memória de produtos e serviços: um modelo, dois vocabulários.

O QUE ESTES TESTES FIXAM
========================
A regra central é a do **prefixo mais específico vencendo**. Sem ela a
tabela seria inútil: o capítulo 39 do NCM traz, nas notas reais desta
base, abraçadeira de conduíte (elétrico), tira de poliéster
(odontológico), bucha de parede (construção) e prato descartável
(copa). Quatro destinos no mesmo capítulo.

E o passo do NCM é de DOIS em dois — capítulo, posição, subposição,
item. Descer de um em um testaria prefixos que não existem na
nomenclatura e gastaria consulta à toa. O código de serviço não tem
essa regra e continua de um em um.

Se essas duas coisas se inverterem numa refatoração, a classificação
continua "funcionando" e passa a errar em silêncio — que é o pior modo
de uma defesa falhar.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_memoria_classificacao \\
         -u gz_mcp --stop-after-init
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_memoria_classificacao")
class TestMemoriaClassificacao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Mapa = cls.env["gz.codigo.servico.conta"]

        def conta(codigo, nome):
            achada = cls.env["account.account"].search(
                [("code", "=", codigo)], limit=1)
            if achada:
                return achada
            vals = {"name": nome, "account_type": "expense", "code": codigo}
            if "company_ids" in cls.env["account.account"]._fields:
                vals["company_ids"] = [(6, 0, [cls.company.id])]
            return cls.env["account.account"].with_company(
                cls.company).create(vals)

        cls.odonto = conta("GZT501", "Material odontológico")
        cls.eletrico = conta("GZT502", "Material elétrico")
        cls.obra = conta("GZT503", "Material de construção")
        cls.medico = conta("GZT504", "Serviços médicos")

    def _mapa(self, tipo, codigo, conta, descricao=""):
        return self.Mapa.create({
            "tipo": tipo, "codigo": codigo, "account_id": conta.id,
            "descricao": descricao or codigo, "company_id": False,
        })

    # ── A regra que sustenta a tabela ─────────────────────────────────

    def test_ncm_mais_especifico_vence(self):
        """Capítulo 39 é construção, MENOS 3920 que é odontológico.

        Escrever a exceção sem listar cem NCMs só é possível se o
        prefixo mais longo ganhar.
        """
        self._mapa("produto", "39", self.obra, "Plásticos")
        self._mapa("produto", "3920", self.odonto, "Tira de poliéster")

        achada = self.Mapa.gz_conta_do_codigo(
            "39202019", company=self.company, tipo="produto")
        self.assertEqual(achada, self.odonto,
                         "o prefixo de 4 dígitos deveria vencer o de 2")

        achada = self.Mapa.gz_conta_do_codigo(
            "39251000", company=self.company, tipo="produto")
        self.assertEqual(achada, self.obra,
                         "sem regra específica, cai na do capítulo")

    def test_servico_mais_especifico_vence(self):
        self._mapa("servico", "0401", self.medico, "Serviços médicos")
        self._mapa("servico", "040102", self.odonto, "Odontologia")
        self.assertEqual(
            self.Mapa.gz_conta_do_codigo("040102", company=self.company),
            self.odonto)
        self.assertEqual(
            self.Mapa.gz_conta_do_codigo("040101", company=self.company),
            self.medico)

    def test_produto_e_servico_nao_se_misturam(self):
        """O mesmo número em vocabulários diferentes é outra coisa."""
        self._mapa("servico", "0401", self.medico)
        self._mapa("produto", "0401", self.eletrico)
        self.assertEqual(
            self.Mapa.gz_conta_do_codigo(
                "040101", company=self.company, tipo="servico"),
            self.medico)
        self.assertEqual(
            self.Mapa.gz_conta_do_codigo(
                "04011000", company=self.company, tipo="produto"),
            self.eletrico)

    def test_ncm_com_pontuacao(self):
        """Alguns emissores mandam '3920.20.19'."""
        self._mapa("produto", "3920", self.odonto)
        self.assertEqual(
            self.Mapa.gz_conta_do_codigo(
                "3920.20.19", company=self.company, tipo="produto"),
            self.odonto)

    def test_sem_mapeamento_devolve_vazio(self):
        """Silêncio é a resposta certa: melhor não sugerir do que
        sugerir errado e o operador confiar."""
        self.assertFalse(self.Mapa.gz_conta_do_codigo(
            "84713012", company=self.company, tipo="produto"))

    def test_codigo_vazio_nao_levanta(self):
        for entrada in (None, "", "   "):
            with self.subTest(entrada=entrada):
                self.assertFalse(self.Mapa.gz_conta_do_codigo(
                    entrada, company=self.company, tipo="produto"))

    def test_mapeamento_da_empresa_vence_o_global(self):
        self._mapa("produto", "9018", self.odonto)
        self.Mapa.create({
            "tipo": "produto", "codigo": "9018",
            "account_id": self.eletrico.id, "descricao": "Exceção local",
            "company_id": self.company.id,
        })
        self.assertEqual(
            self.Mapa.gz_conta_do_codigo(
                "90183919", company=self.company, tipo="produto"),
            self.eletrico)

    def test_inativo_e_ignorado(self):
        registro = self._mapa("produto", "9018", self.odonto)
        registro.active = False
        self.assertFalse(self.Mapa.gz_conta_do_codigo(
            "90183919", company=self.company, tipo="produto"))


@tagged("post_install", "-at_install", "gz_memoria_classificacao")
class TestSugestaoCombinada(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Ferramenta = cls.env["ai.tool"].sudo()
        cls.conta = cls.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)

    def test_sem_fonte_orienta_em_vez_de_calar(self):
        """O operador precisa saber que o sistema não sabe — e que a
        escolha dele vai virar memória."""
        r = self.Ferramenta._gz_sugerir_conta_linha(
            codigo="99999999", tipo="produto", company=self.company)
        self.assertEqual(r["sugestoes"], [])
        self.assertIn("manualmente", r["orientacao"].lower())

    def test_codigo_fiscal_sozinho_ja_sugere(self):
        """A fonte que acerta FORNECEDOR NOVO.

        A memória por fornecedor não tem o que dizer na primeira
        compra; o NCM tem, porque descreve a mercadoria.
        """
        self.env["gz.codigo.servico.conta"].create({
            "tipo": "produto", "codigo": "9018",
            "account_id": self.conta.id, "descricao": "Odontológico",
            "company_id": False,
        })
        r = self.Ferramenta._gz_sugerir_conta_linha(
            codigo="90183919", tipo="produto", company=self.company)
        self.assertEqual(len(r["sugestoes"]), 1)
        self.assertEqual(r["sugestoes"][0]["origem"], "fiscal")
        self.assertIn("NCM", r["sugestoes"][0]["razao"])

    def test_parceiro_vazio_nao_quebra(self):
        """No wizard, exceção aqui apaga a tela inteira de sugestões."""
        r = self.Ferramenta._gz_sugerir_conta_linha(
            codigo=None, partner=self.env["res.partner"],
            descricao="QUALQUER COISA", company=self.company)
        self.assertIn("sugestoes", r)
