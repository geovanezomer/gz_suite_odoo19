# -*- coding: utf-8 -*-
"""Divergência de caixa: pagamento confirmado no Asaas e não registrado.

**A sequência que estes testes protegem.** O Asaas confirma o
pagamento, a transação vira `done`, o `account.payment` falha ao postar
— e antes disso ninguém era avisado. O título continuava em aberto no
Odoo com o dinheiro já na conta, e a diferença só aparecia na
conciliação bancária, semanas depois.

`_logger.exception` num webhook que roda de madrugada é o mesmo que
silêncio. Estes testes fixam duas propriedades que se completam:

1. **A falha não derruba o webhook.** Levantar faria o Asaas reenviar o
   evento, e um problema viraria dois.
2. **A falha aparece onde alguém olha.** Atividade no documento, não
   linha de log.

Uma sem a outra não serve: engolir sem avisar era o defeito original;
avisar derrubando seria trocar um problema por outro.

Este é o primeiro arquivo de teste do módulo — 3.036 linhas até agora
sem nenhum.

Rodar com:
    odoo -d gzcon --test-enable -u payment_asaas_novo \\
         --test-tags /payment_asaas_novo:TestDivergenciaCaixa \\
         --stop-after-init
"""
from unittest.mock import patch

from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "asaas_divergencia")
class TestDivergenciaCaixa(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.parceiro = cls.env["res.partner"].create(
            {"name": "Cliente Asaas Teste"})
        cls.provider = cls.env["payment.provider"].search(
            [("code", "=", "asaas_novo")], limit=1)

    def _transacao(self):
        """Transação mínima, sem depender do provider estar configurado."""
        if not self.provider:
            self.skipTest("Provider asaas_novo não instalado nesta base.")
        return self.env["payment.transaction"].create({
            "provider_id": self.provider.id,
            "reference": "GZ-ASAAS-TESTE-01",
            "amount": 1500.0,
            "currency_id": self.env.company.currency_id.id,
            "partner_id": self.parceiro.id,
            "asaas_payment_id": "pay_teste_123",
        })

    def _pagamento_que_falha(self):
        """Um `account.payment` cujo `action_post` levanta."""
        pagamento = self.env["account.payment"].create({
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": self.parceiro.id,
            "amount": 1500.0,
        })
        return pagamento

    # ── As duas propriedades centrais ─────────────────────────────────

    def test_falha_ao_postar_nao_derruba_o_webhook(self):
        """Levantar faria o Asaas reenviar o evento — um problema vira dois."""
        tx = self._transacao()
        if "payment_id" not in tx._fields:
            self.skipTest("Campo payment_id ausente nesta versão.")
        tx.payment_id = self._pagamento_que_falha()

        with patch.object(type(tx.payment_id), "action_post",
                          side_effect=ValueError("conta não configurada")):
            # Não levanta: a asserção é a ausência de exceção.
            tx._asaas_finalize_linked_payment()

    def test_falha_ao_postar_cria_atividade(self):
        """A propriedade que corrige o defeito.

        Sem isto, o dinheiro entra e o título fica aberto sem que nada
        no sistema aponte a divergência.
        """
        tx = self._transacao()
        if "payment_id" not in tx._fields:
            self.skipTest("Campo payment_id ausente nesta versão.")
        pagamento = self._pagamento_que_falha()
        tx.payment_id = pagamento
        antes = self.env["mail.activity"].search_count([])

        with patch.object(type(pagamento), "action_post",
                          side_effect=ValueError("conta não configurada")):
            tx._asaas_finalize_linked_payment()

        self.assertGreater(
            self.env["mail.activity"].search_count([]), antes,
            "A falha tem que virar atividade — log não é aviso.")

    def test_atividade_diz_o_que_aconteceu_e_o_que_esta_em_risco(self):
        """Atividade que só diz "erro" obriga a investigar do zero."""
        tx = self._transacao()
        if "payment_id" not in tx._fields:
            self.skipTest("Campo payment_id ausente nesta versão.")
        pagamento = self._pagamento_que_falha()
        tx.payment_id = pagamento

        with patch.object(type(pagamento), "action_post",
                          side_effect=ValueError("conta não configurada")):
            tx._asaas_finalize_linked_payment()

        atividade = self.env["mail.activity"].search([], order="id desc",
                                                     limit=1)
        nota = atividade.note or ""
        self.assertIn("GZ-ASAAS-TESTE-01", nota, "Falta a referência.")
        self.assertIn("pay_teste_123", nota, "Falta a cobrança no Asaas.")
        self.assertIn("conta não configurada", nota, "Falta o erro.")
        self.assertIn("conciliação bancária", nota,
                      "Falta dizer onde a diferença vai aparecer.")

    def test_atividade_tem_responsavel(self):
        """Atividade órfã ninguém vê — recriaria o silêncio."""
        tx = self._transacao()
        if "payment_id" not in tx._fields:
            self.skipTest("Campo payment_id ausente nesta versão.")
        pagamento = self._pagamento_que_falha()
        tx.payment_id = pagamento

        with patch.object(type(pagamento), "action_post",
                          side_effect=ValueError("falha")):
            tx._asaas_finalize_linked_payment()

        atividade = self.env["mail.activity"].search([], order="id desc",
                                                     limit=1)
        self.assertTrue(atividade.user_id)

    # ── Caminho feliz ─────────────────────────────────────────────────

    def test_sucesso_nao_gera_atividade(self):
        """Atividade em todo pagamento treina o financeiro a ignorá-la."""
        tx = self._transacao()
        if "payment_id" not in tx._fields:
            self.skipTest("Campo payment_id ausente nesta versão.")
        pagamento = self._pagamento_que_falha()
        tx.payment_id = pagamento
        antes = self.env["mail.activity"].search_count([])

        with patch.object(type(pagamento), "action_post",
                          return_value=True):
            tx._asaas_finalize_linked_payment()

        self.assertEqual(self.env["mail.activity"].search_count([]), antes)

    def test_sem_pagamento_vinculado_nao_faz_nada(self):
        tx = self._transacao()
        if "payment_id" not in tx._fields:
            self.skipTest("Campo payment_id ausente nesta versão.")
        antes = self.env["mail.activity"].search_count([])
        tx._asaas_finalize_linked_payment()
        self.assertEqual(self.env["mail.activity"].search_count([]), antes)

    # ── Robustez do próprio alerta ────────────────────────────────────

    def test_falha_ao_alertar_nao_vira_segunda_falha(self):
        """Falhar ao avisar sobre uma falha não pode derrubar o webhook.

        Aí seriam duas coisas quebradas — mas a primeira já está no log,
        e o Asaas não reenvia o evento por causa da segunda.
        """
        tx = self._transacao()
        if "payment_id" not in tx._fields:
            self.skipTest("Campo payment_id ausente nesta versão.")
        pagamento = self._pagamento_que_falha()
        tx.payment_id = pagamento

        with patch.object(type(pagamento), "action_post",
                          side_effect=ValueError("falha")), \
             patch.object(type(tx), "_asaas_documento_para_alerta",
                          side_effect=ValueError("sem documento")):
            tx._asaas_finalize_linked_payment()  # não levanta
