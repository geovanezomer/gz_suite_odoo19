# -*- coding: utf-8 -*-
"""Conciliação — defeitos 15, 16 e 18 do grupo B (09/10/2026).

Rodar: --test-tags gz_conciliacao_correcoes
"""
from datetime import date, timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_conciliacao_correcoes")
class TestConciliacaoCorrecoes(TransactionCase):

    def setUp(self):
        super().setUp()
        self.banco = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", self.env.company.id)],
            limit=1)
        if not self.banco:
            self.skipTest("Base sem diário bancário.")

    def _linha(self, dia, ref="TESTE PENDENTE"):
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.banco.id, "date": dia, "amount": -10.0,
            "payment_ref": ref})

    # ── B15 ─────────────────────────────────────────────────────────
    def test_b15_linha_adiada_volta_a_fila_no_dia(self):
        hoje = fields.Date.context_today(self.env["account.move"])
        linha = self._linha(hoje)
        linha.sudo().write({"gz_adiada_ate": hoje + timedelta(days=1)})
        self.assertEqual(linha.gz_situacao, "adiada")
        linha.flush_recordset()
        # O prazo vence: a data gravada passa a ser ontem, sem ninguém
        # mexer no campo de que a situação depende.
        self.env.cr.execute(
            "UPDATE account_bank_statement_line SET gz_adiada_ate = %s "
            "WHERE id = %s", (hoje - timedelta(days=1), linha.id))
        linha.invalidate_recordset(["gz_adiada_ate", "gz_situacao"])
        self.assertEqual(linha.gz_situacao, "adiada", "armazenada: não muda só")
        self.env["account.bank.statement.line"]._cron_gz_reabrir_adiadas()
        linha.invalidate_recordset(["gz_situacao"])
        self.assertEqual(linha.gz_situacao, "pendente")
        self.assertTrue(self.env.ref("gz_financeiro_br.cron_gz_reabrir_adiadas"))

    # ── B16 ─────────────────────────────────────────────────────────
    def test_b16_linha_adiada_pelo_mcp_nao_e_esquecida(self):
        hoje = fields.Date.context_today(self.env["account.move"])
        antiga = self._linha(hoje - timedelta(days=60), "ESQUECIDA 2030")
        adiada = self._linha(hoje - timedelta(days=60), "ADIADA 2030")
        # Onde o extrato_adiar agenda: no LANÇAMENTO da linha.
        adiada.move_id.activity_schedule(
            "mail.mail_activity_data_todo", date_deadline=hoje,
            summary="Conciliação: identificar lançamento")
        bloco = self.env["gz.pendencias.financeiro"]._gz_extrato_esquecido(
            [self.env.company.id], hoje, limite=1000)
        textos = [i.get("titulo") for i in (bloco or {}).get("itens", [])]
        self.assertTrue(any("ESQUECIDA 2030" in (t or "") for t in textos))
        self.assertFalse(any("ADIADA 2030" in (t or "") for t in textos),
                         "a linha adiada tem dono e prazo")

    # ── B18 ─────────────────────────────────────────────────────────
    def test_b18_assistente_criado_por_codigo_nasce_com_padrao(self):
        linha = self._linha(date(2030, 3, 1), "TARIFA PACOTE SERVICOS 03/2030")
        conta = self.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)
        assistente = self.env["gz.criar.regra.wizard"].create({
            "line_id": linha.id, "account_id": conta.id})
        self.assertTrue(assistente.padrao)
        self.assertTrue(assistente.nome)
        self.assertIn("TARIFA", assistente.padrao.upper())
