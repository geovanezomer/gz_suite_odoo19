# -*- coding: utf-8 -*-
"""Código do cliente POR CONTA do Asaas (29/09/2026).

Quem já era cliente do Asaas da Convsul recebia "Customer inválido" no
cartão da loja da DUDA: o contato levava o código de outra conta."""
from unittest.mock import MagicMock, patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "asaas_cliente_conta")
class TestClientePorConta(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = cls.env["payment.provider"].search([("code", "=", "asaas_novo")], limit=1)
        cls.parceiro = cls.env["res.partner"].create({
            "name": "Cliente Duas Contas", "vat": "529.982.247-25",
            "asaas_customer_id": "cus_da_convsul"})

    def setUp(self):
        super().setUp()
        if not self.provider:
            self.skipTest("Provider asaas_novo não instalado nesta base.")

    def _cliente(self, legado_existe):
        cli = MagicMock()
        if legado_existe:
            cli.get_customer.return_value = {"id": "cus_da_convsul"}
        else:
            cli.get_customer.side_effect = UserError("Asaas (404): não encontrado")
        cli.find_customer_by_cpfcnpj.return_value = {"id": "cus_da_duda"}
        return cli

    def test_codigo_de_outra_conta_nao_e_usado(self):
        cli = self._cliente(legado_existe=False)
        with patch.object(type(self.provider), "_get_asaas_client", return_value=cli):
            codigo = self.parceiro._asaas_get_or_create_customer(self.provider)
        self.assertEqual(codigo, "cus_da_duda", "achado pelo CPF na conta certa")
        self.assertEqual(self.parceiro.asaas_customer_id, "cus_da_convsul",
                         "o código da outra conta continua valendo lá")

    def test_codigo_antigo_valido_nesta_conta_e_aproveitado(self):
        cli = self._cliente(legado_existe=True)
        with patch.object(type(self.provider), "_get_asaas_client", return_value=cli):
            codigo = self.parceiro._asaas_get_or_create_customer(self.provider)
        self.assertEqual(codigo, "cus_da_convsul")
        cli.find_customer_by_cpfcnpj.assert_not_called()

    def test_guardado_por_conta_e_sem_nova_consulta(self):
        cli = self._cliente(legado_existe=False)
        with patch.object(type(self.provider), "_get_asaas_client", return_value=cli):
            self.parceiro._asaas_get_or_create_customer(self.provider)
            self.parceiro._asaas_get_or_create_customer(self.provider)
        self.assertEqual(cli.get_customer.call_count, 1, "conferido uma vez só")
        self.assertEqual(self.env["res.partner"]._asaas_por_cliente("cus_da_duda"), self.parceiro)

    def test_cobranca_refaz_o_cliente_recusado_uma_vez(self):
        cli = self._cliente(legado_existe=True)
        cli.create_payment.side_effect = [
            UserError("Asaas (400): Customer inválido ou não informado."),
            {"id": "pay_ok", "status": "CONFIRMED"}]
        tx = self.env["payment.transaction"].create({
            "provider_id": self.provider.id, "reference": "GZ-CLI-CONTA-01", "amount": 10.0,
            "partner_id": self.parceiro.id, "currency_id": self.env.company.currency_id.id})
        with patch.object(type(self.provider), "_get_asaas_client", return_value=cli):
            resposta = tx._asaas_enviar_cobranca({"customer": "cus_da_convsul", "value": 10.0})
        self.assertEqual(resposta["id"], "pay_ok")
        segunda = cli.create_payment.call_args_list[1][0][0]
        self.assertEqual(segunda["customer"], "cus_da_duda", "refeito pelo CPF, sem o legado")

    def test_outro_erro_nao_tenta_de_novo(self):
        cli = self._cliente(legado_existe=True)
        cli.create_payment.side_effect = UserError("Asaas (400): Cartão recusado.")
        tx = self.env["payment.transaction"].create({
            "provider_id": self.provider.id, "reference": "GZ-CLI-CONTA-02", "amount": 10.0,
            "partner_id": self.parceiro.id, "currency_id": self.env.company.currency_id.id})
        with patch.object(type(self.provider), "_get_asaas_client", return_value=cli):
            with self.assertRaisesRegex(UserError, "Cartão recusado"):
                tx._asaas_enviar_cobranca({"customer": "x", "value": 10.0})
        self.assertEqual(cli.create_payment.call_count, 1)
