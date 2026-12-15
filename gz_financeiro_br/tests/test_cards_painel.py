# -*- coding: utf-8 -*-
"""O card "Menor saldo projetado" no painel principal.

Responde a pergunta que o "Saldo em caixa" não responde: não quanto
tenho hoje, mas quanto vou ter no pior dia dos próximos 60 — o número
que decide antecipação, adiamento e retirada. O cálculo mora no
gz_financeiro_br; aqui se testa a ponte e a degradação.

Nota de história: esta suíte já cobriu um segundo card ("Parado sem
documento"), removido a pedido — contas a receber já responde aquela
pergunta pelo caminho normal. Se a ideia voltar, o commit desta remoção
tem a implementação completa das duas pernas (fatura sem NFS-e e
despesa a prestar).
"""
from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_painel_cards")
class TestCardsPainel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Painel = cls.env["gz.painel.financeiro"]

    def test_ponto_minimo_vem_do_fluxo(self):
        card = self.Painel._gz_card_ponto_minimo()
        self.assertTrue(card)
        self.assertEqual(card["rotulo"], "Menor saldo projetado")
        self.assertIn("valor", card)
        self.assertIn("nota", card)

    def test_painel_inteiro_carrega(self):
        """O contrato do template: a chave nova entra em indicadores e
        o laço a filtra quando ausente; os quatro originais continuam."""
        dados = self.Painel.get_painel_data(meses=12)
        self.assertIn("indicadores", dados)
        for chave in ("receita", "despesa", "saldo", "resultado"):
            self.assertIn(chave, dados["indicadores"])
        self.assertNotIn("sem_documento", dados["indicadores"],
                         "o card removido não pode voltar por acidente")
