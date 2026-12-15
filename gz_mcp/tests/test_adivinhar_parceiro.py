# -*- coding: utf-8 -*-
"""Identificação de parceiro pelo histórico do extrato.

O caso: 39 PIX a pessoa física num extrato de uma semana, quase todos
salário. O nome está no histórico — "Pix Enviado LIDIANE DAMASIO
STEINBACK" — e a funcionária está cadastrada. A versão anterior só
achava por igualdade exata ou prefixo, sem normalizar acento; "LIDIANE
DAMÁSIO" com acento nunca casava com o extrato sem.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_adivinhar_parceiro \\
         -u gz_mcp --stop-after-init
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_adivinhar_parceiro")
class TestAdivinharParceiro(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Ferramenta = cls.env["ai.tool"].sudo()
        P = cls.env["res.partner"]
        # Nome FICTÍCIO (26/09/2026): o anterior era de uma pessoa real da
        # base, e a busca achava a real antes da criada pelo teste.
        cls.lidiane = P.create({"name": "Zoraide Ábramo Quintanilha"})
        cls.icara = P.create({"name": "CONVSUL CONVENIOS ICARA LTDA",
                              "vat": "54.319.416/0001-04",
                              "is_company": True})
        cls.silva1 = P.create({"name": "João da Silva"})
        cls.silva2 = P.create({"name": "Maria da Silva"})

    def _adivinhar(self, descricao, contraparte=None):
        return self.Ferramenta._gz_adivinhar_parceiro({
            "descricao": descricao,
            "contraparte": contraparte if contraparte is not None
            else descricao,
        })

    def test_cnpj_no_historico_e_a_fonte_mais_certa(self):
        """"Pix Recebido 54319416000104" acha a Içara pelo documento."""
        self.assertEqual(
            self._adivinhar("Pix Recebido 54319416000104", contraparte=""),
            self.icara.id)

    def test_nome_com_acento_casa_com_extrato_sem(self):
        """A versão anterior falhava aqui."""
        self.assertEqual(
            self._adivinhar("Pix Enviado ZORAIDE ABRAMO QUINTANILHA",
                            contraparte="ZORAIDE ABRAMO QUINTANILHA"),
            self.lidiane.id)

    def test_ordem_ou_corte_do_nome_nao_impede(self):
        """Banco cortou o nome: dois tokens bastam."""
        self.assertEqual(
            self._adivinhar("Pix Enviado QUINTANILHA ZORAIDE",
                            contraparte="QUINTANILHA ZORAIDE"),
            self.lidiane.id)

    def test_ambiguidade_devolve_nada(self):
        """Dois "SILVA": chutar seria parceiro errado na fatura."""
        self.assertFalse(
            self._adivinhar("Pix Enviado DA SILVA", contraparte="DA SILVA"))

    def test_tokens_curtos_nao_casam(self):
        """"DE", "DA", "E" não contam — senão tudo casa com tudo."""
        self.assertFalse(
            self._adivinhar("Pix Enviado DE E DA", contraparte="DE E DA"))

    def test_nome_curto_demais_devolve_nada(self):
        self.assertFalse(self._adivinhar("Pix", contraparte="Pix"))
