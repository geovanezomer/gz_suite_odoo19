# -*- coding: utf-8 -*-
"""Correções de 22/09/2026 — cada teste FALHA contra o código anterior.

Rodar (LOCAL, nunca no VPS):
    odoo -d gzcon --test-enable -u payment_asaas_novo \\
         --test-tags asaas_2209 --stop-after-init
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from ..models.payment_asaas_invoice import PARAM_NFSE_ASAAS


@tagged("post_install", "-at_install", "asaas_2209")
class TestRodada2209(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = cls.env["payment.provider"].search(
            [("code", "=", "asaas_novo")], limit=1)
        cls.parceiro = cls.env["res.partner"].create(
            {"name": "Paciente Parcelado", "asaas_customer_id": "cus_t2209"})

    def setUp(self):
        super().setUp()
        if not self.provider:
            self.skipTest("Provider asaas_novo não instalado nesta base.")

    def _tx(self, valor=100.0, ref="GZ-2209-01"):
        return self.env["payment.transaction"].create({
            "provider_id": self.provider.id, "reference": ref,
            "amount": valor, "partner_id": self.parceiro.id,
            "currency_id": self.env.company.currency_id.id,
        })

    # ── A3 · parcelamento ────────────────────────────────────────────
    def test_parcelado_manda_total_e_nao_parcela_arredondada(self):
        """Antes: installmentValue=33.33 → 3 x 33,33 = 99,99."""
        payload = self._tx(100.0)._asaas_aplicar_parcelamento({}, 3)
        self.assertEqual(payload.get("totalValue"), 100.0)
        self.assertEqual(payload.get("installmentCount"), 3)
        self.assertNotIn("installmentValue", payload)
        self.assertNotIn("value", payload,
                         "value é só para cobrança avulsa")

    def test_avulsa_manda_so_value(self):
        payload = self._tx(100.0)._asaas_aplicar_parcelamento({}, 1)
        self.assertEqual(payload, {"value": 100.0})

    def test_cartao_direto_parcelado_sem_value(self):
        """Antes: `value` + `installmentCount`, fora do formato."""
        tx = self._tx(200.0, "GZ-2209-02")
        with patch.object(type(self.parceiro),
                          "_asaas_get_or_create_customer",
                          return_value="cus_t2209"):
            payload = tx._asaas_prepare_direct_card_payload(
                {"installments": 3, "holder_name": "X"}, "127.0.0.1")
        self.assertEqual(payload["totalValue"], 200.0)
        self.assertNotIn("value", payload)

    # ── M3 · 408 ─────────────────────────────────────────────────────
    def test_webhook_sem_transacao_nao_chama_a_api(self):
        """Antes: `_sync_from_asaas_by_id` fazia GET dentro do webhook."""
        Charge = self.env["payment.asaas.charge"]
        payload = {"id": "evt_2209", "event": "PAYMENT_RECEIVED",
                   "payment": {"id": "pay_sem_tx_2209", "status": "RECEIVED",
                               "value": 89.9, "billingType": "PIX",
                               "dueDate": "22/09/2026",
                               "customer": "cus_t2209"}}
        with patch.object(type(Charge), "_sync_from_asaas_by_id",
                          side_effect=AssertionError("chamou a API")):
            self.env["payment.transaction"].with_context(
                asaas_provider_id=self.provider.id,
            )._asaas_process_webhook(payload)
        espelho = Charge.search([("asaas_id", "=", "pay_sem_tx_2209")])
        self.assertTrue(espelho, "o espelho tem de nascer do payload")
        self.assertEqual(espelho.value, 89.9)
        self.assertEqual(espelho.partner_id, self.parceiro)

    # ── A4 · savepoint ───────────────────────────────────────────────
    def test_postagem_parcial_e_desfeita(self):
        """Antes: o que `action_post` gravou antes de falhar era commitado."""
        tx = self._tx(1500.0, "GZ-2209-03")
        if "payment_id" not in tx._fields:
            self.skipTest("payment_id ausente nesta versão.")
        pagamento = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer",
            "partner_id": self.parceiro.id, "amount": 1500.0})
        tx.payment_id = pagamento

        def posta_pela_metade(pag):
            pag.write({"amount": 999.0})
            raise UserError("falhou no meio")

        with patch.object(type(pagamento), "action_post", autospec=True,
                          side_effect=posta_pela_metade):
            tx._asaas_finalize_linked_payment()
        self.assertEqual(pagamento.amount, 1500.0,
                         "gravação parcial tem de ser desfeita")

    # ── Emissor único ───────────────────────────────────────────────
    def _nota(self):
        return self.env["payment.asaas.invoice"].create({
            "provider_id": self.provider.id, "partner_id": self.parceiro.id,
            "value": 100.0, "service_description": "Consulta"})

    def test_emissao_pelo_asaas_bloqueada_por_padrao(self):
        self.env["ir.config_parameter"].sudo().set_param(PARAM_NFSE_ASAAS, "0")
        with self.assertRaisesRegex(UserError, "emissor único"):
            self._nota().action_schedule()

    def test_emissao_liberada_pelo_parametro_chega_na_api(self):
        self.env["ir.config_parameter"].sudo().set_param(PARAM_NFSE_ASAAS, "1")
        nota = self._nota()
        with patch.object(type(nota), "_build_payload", return_value={}), \
             patch.object(type(self.provider), "_get_asaas_client") as cli:
            cli.return_value.schedule_invoice.return_value = {
                "id": "inv_lib", "status": "SCHEDULED"}
            nota.action_schedule()
        self.assertEqual(nota.asaas_id, "inv_lib")

    def test_nota_externa_vira_espelho_e_alerta(self):
        """Antes: `_logger.info('não encontrada')` e mais nada."""
        Atividade = self.env["mail.activity"]
        antes = Atividade.search_count([])
        self.env["payment.asaas.invoice"].with_context(
            asaas_provider_id=self.provider.id,
        )._process_webhook({"event": "INVOICE_AUTHORIZED", "invoice": {
            "id": "inv_ext_2209", "status": "AUTHORIZED",
            "customer": "cus_t2209", "value": 300, "number": "4711",
            "effectiveDate": "2026-09-22", "payment": None}})
        nota = self.env["payment.asaas.invoice"].search(
            [("asaas_id", "=", "inv_ext_2209")])
        self.assertTrue(nota)
        self.assertEqual(nota.status, "AUTHORIZED")
        self.assertGreater(Atividade.search_count([]), antes,
                           "nota que o Odoo não pediu tem de virar aviso")

    def test_status_desconhecido_nao_derruba_o_webhook(self):
        """Status novo no Selection levantaria ValueError → 500 em laço."""
        nota = self._nota()
        nota._apply_asaas_data({"id": "inv_novo", "status": "STATUS_NOVO"})
        self.assertEqual(nota.status, "SCHEDULED")
