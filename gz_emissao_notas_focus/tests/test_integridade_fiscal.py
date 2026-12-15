# -*- coding: utf-8 -*-
"""Integridade entre fatura e documento fiscal.

O tema comum destes testes: a fatura no Odoo e a NFS-e na prefeitura
não podem divergir. Cada caso cobre um caminho que permitia divergência
sem qualquer aviso — reabrir fatura com nota autorizada, cancelar a
fatura sem cancelar a nota, cancelar a nota e esquecer a fatura, emitir
nota de crédito como se fosse prestação nova.
"""
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_fiscal_integridade")
class TestIntegridadeFiscal(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Move = cls.env["account.move"]
        cls.cliente = cls.env["res.partner"].create({
            "name": "Tomador Teste", "vat": "52998224725"})
        cls.produto = cls.env["product.product"].create({
            "name": "Consultoria", "type": "service", "list_price": 500.0})

    def _fatura(self, estado_fiscal="not_sent", post=True, **extra):
        vals = {
            "move_type": "out_invoice",
            "partner_id": self.cliente.id,
            "invoice_date": fields.Date.context_today(self.Move),
            "invoice_line_ids": [(0, 0, {
                "product_id": self.produto.id,
                "quantity": 1, "price_unit": 500.0})],
        }
        vals.update(extra)
        move = self.Move.create(vals)
        if post:
            move.action_post()
        if estado_fiscal != "not_sent":
            move.write({
                "l10n_br_fiscal_state": estado_fiscal,
                "l10n_br_fiscal_ref": "TESTE-REF-1",
                "l10n_br_fiscal_number": "123",
            })
        return move

    # ── Item 1: reabertura e cancelamento bloqueados ──────────────────

    def test_draft_bloqueado_com_nota_autorizada(self):
        """O defeito central: reabrir, alterar o valor e relançar
        deixava prefeitura e contabilidade dizendo coisas diferentes."""
        move = self._fatura("authorized")
        with self.assertRaises(UserError):
            move.button_draft()
        self.assertEqual(move.state, "posted")

    def test_draft_bloqueado_com_nota_pendente(self):
        """Pendente também trava: a nota está NA FILA da prefeitura."""
        move = self._fatura("pending")
        with self.assertRaises(UserError):
            move.button_draft()

    def test_cancel_bloqueado_com_nota_autorizada(self):
        """Cancelar a fatura no Odoo não cancela a nota na prefeitura."""
        move = self._fatura("authorized")
        with self.assertRaises(UserError):
            move.button_cancel()

    def test_draft_liberado_sem_nota_e_apos_cancelamento(self):
        """A guarda não pode virar cadeado: sem nota, e com nota já
        cancelada, o fluxo normal do Odoo segue valendo."""
        sem_nota = self._fatura("not_sent")
        sem_nota.button_draft()
        self.assertEqual(sem_nota.state, "draft")

        cancelada = self._fatura("cancelled")
        cancelada.button_draft()
        self.assertEqual(cancelada.state, "draft")

    # ── Item 4: nota de crédito não emite DPS ─────────────────────────

    def test_out_refund_nao_emite(self):
        """out_refund passava pela validação e o payload era o de
        PRESTAÇÃO — documento fiscal errado na prefeitura."""
        estorno = self._fatura(move_type="out_refund")
        with self.assertRaises(UserError):
            estorno.gz_emitir_nota()

    # ── Item 2: destino da fatura após cancelar a nota ────────────────

    def _wizard_cancelamento(self, move, destino):
        return self.env["l10n_br.fiscal.cancel.wizard"].create({
            "move_id": move.id,
            "justificativa": "Valor incorreto na prestação do serviço.",
            "destino_fatura": destino,
        })

    def _cancelar_com_api_mockada(self, wizard):
        class FakeClient:
            def cancel_nfse(self, ref, justificativa):
                return {"status": "cancelado"}
        with patch.object(
                type(wizard.move_id.company_id), "_get_fiscal_api_client",
                lambda self: FakeClient()):
            return wizard.action_confirm_cancel()

    def test_cancelamento_com_reversao_cria_estorno(self):
        move = self._fatura("authorized")
        wizard = self._wizard_cancelamento(move, "reverter")
        acao = self._cancelar_com_api_mockada(wizard)

        self.assertEqual(move.l10n_br_fiscal_state, "cancelled")
        estorno = self.Move.search([
            ("reversed_entry_id", "=", move.id)])
        self.assertTrue(estorno, "a nota de crédito não foi criada")
        self.assertEqual(estorno.state, "draft",
                         "o estorno deve nascer em rascunho para revisão")
        self.assertEqual(acao.get("res_id"), estorno.id,
                         "o wizard deve abrir o estorno criado")

    def test_cancelamento_para_reemissao_suspende_cobranca(self):
        move = self._fatura("authorized")
        wizard = self._wizard_cancelamento(move, "reemitir")
        self._cancelar_com_api_mockada(wizard)

        self.assertEqual(move.l10n_br_fiscal_state, "cancelled")
        self.assertFalse(self.Move.search_count(
            [("reversed_entry_id", "=", move.id)]),
            "reemissão não deve criar estorno")
        if hasattr(move, "gz_cobranca_bloqueada"):
            self.assertTrue(move.gz_cobranca_bloqueada,
                            "a régua cobraria uma fatura sem nota fiscal")

    def test_apos_cancelar_a_fatura_destrava(self):
        """Fecha o ciclo com o item 1: cancelou a nota pelo wizard, a
        fatura volta a aceitar button_draft."""
        move = self._fatura("authorized")
        wizard = self._wizard_cancelamento(move, "reemitir")
        self._cancelar_com_api_mockada(wizard)
        move.button_draft()
        self.assertEqual(move.state, "draft")

    # ── Item 3: rejeição gera atividade, sem duplicar ─────────────────

    def test_erro_fiscal_gera_atividade_uma_vez(self):
        move = self._fatura("pending")
        move._gz_avisar_erro_fiscal("Código de serviço inválido")
        move._gz_avisar_erro_fiscal("Código de serviço inválido")

        atividades = self.env["mail.activity"].search([
            ("res_model", "=", "account.move"),
            ("res_id", "=", move.id)])
        self.assertEqual(len(atividades), 1,
                         "o cron reexecutado empilharia atividades")

    def test_pendente_antiga_vira_erro(self):
        """Corte de idade: ref órfã não pode ser consultada para sempre."""
        move = self._fatura("pending")
        move.l10n_br_fiscal_sent_at = fields.Datetime.subtract(
            fields.Datetime.now(), days=5)

        class FakeClient:
            def consult_nfse(self, ref):
                return {"status": "processando_autorizacao"}
        with patch.object(type(move.company_id), "_get_fiscal_api_client",
                          lambda self: FakeClient()):
            self.Move._cron_check_fiscal_status()

        self.assertEqual(move.l10n_br_fiscal_state, "error")

    def test_pendente_recente_continua_pendente(self):
        move = self._fatura("pending")
        move.l10n_br_fiscal_sent_at = fields.Datetime.now()

        class FakeClient:
            def consult_nfse(self, ref):
                return {"status": "processando_autorizacao"}
        with patch.object(type(move.company_id), "_get_fiscal_api_client",
                          lambda self: FakeClient()):
            self.Move._cron_check_fiscal_status()

        self.assertEqual(move.l10n_br_fiscal_state, "pending")

    # ── Item 5: pré-validação lista tudo de uma vez ───────────────────

    def test_pendencias_listadas_em_lote(self):
        """A emissão listava um problema por vez (UserError em série);
        a pré-validação devolve todos juntos."""
        rascunho = self._fatura(post=False)
        pendencias = rascunho._gz_validar_pre_emissao()
        self.assertGreaterEqual(
            len(pendencias), 2,
            "fatura em rascunho e sem código de serviço tem no mínimo "
            "duas pendências — a lista deve trazer ambas")

    def test_fatura_completa_sem_pendencias_de_dados(self):
        move = self._fatura()
        move.company_id.write({"vat": "11444777000161"})
        if "l10n_br_city_ibge_code" in move.company_id._fields:
            move.company_id.l10n_br_city_ibge_code = "4204251"
        if "l10n_br_service_code" in move._fields:
            move.l10n_br_service_code = "17.01"
        pendencias = move._gz_validar_pre_emissao()
        self.assertFalse(pendencias,
                         "fatura completa não deve ter pendências: %s"
                         % pendencias)
