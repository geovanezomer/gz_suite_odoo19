# -*- coding: utf-8 -*-
"""Fiscal — 22/09/2026. Cada teste FALHA contra o código anterior.

Rodar (LOCAL):
    --test-tags gz_fiscal_2209
"""
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_fiscal_2209")
class TestFiscal2209(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Move = cls.env["account.move"]
        cls.dr_a = cls.env["res.partner"].create(
            {"name": "Dr. A PJ", "vat": "11.222.333/0001-81"})
        cls.dr_b = cls.env["res.partner"].create(
            {"name": "Dr. B PJ", "vat": "44.555.666/0001-73"})

    def _fatura(self, parceiro, ref, narration=""):
        return self.Move.create({
            "move_type": "in_invoice", "partner_id": parceiro.id,
            "ref": ref, "narration": narration,
            "company_id": self.env.company.id,
        })

    def _nfse(self, numero, chave, doc):
        return {"tipo_documento": "NFSe", "numero": numero, "chave": chave,
                "emitente": {"documento": doc}}

    # ── Duplicidade ──────────────────────────────────────────────────
    def test_mesmo_numero_prestadores_diferentes_nao_e_duplicata(self):
        """Antes: 'NFS-e 15' do Dr. A bloqueava a 'NFS-e 15' do Dr. B."""
        self._fatura(self.dr_a, "NFS-e 15", "Chave: CHAVEA15")
        alvo = self.Move.new({"move_type": "in_invoice",
                              "company_id": self.env.company.id})
        self.assertFalse(alvo.gz_nfe_ja_lancada(
            self._nfse("15", "CHAVEB15", "44555666000173")))

    def test_mesma_chave_e_duplicata_mesmo_com_ref_diferente(self):
        """O caminho da caixa de entrada grava 'NFS-e 15 — NOME'."""
        existente = self._fatura(self.dr_a, "NFS-e 15 — DR A",
                                 "Chave: CHAVEA15")
        achado = self.Move.gz_nfe_ja_lancada(
            self._nfse("15", "CHAVEA15", "11222333000181"))
        self.assertEqual(achado["id"], existente.id)

    def test_sem_chave_ref_so_vale_para_o_mesmo_emitente(self):
        existente = self._fatura(self.dr_a, "NFS-e 15")
        alvo = self.Move.new({"move_type": "in_invoice",
                              "company_id": self.env.company.id})
        self.assertEqual(
            alvo.gz_nfe_ja_lancada(self._nfse("15", "", "11222333000181"))[
                "id"], existente.id)
        self.assertFalse(
            alvo.gz_nfe_ja_lancada(self._nfse("15", "", "44555666000173")))

    # ── Fatura provisória da prévia ─────────────────────────────────
    def _wizard(self, provisorio):
        move = self.Move.create({"move_type": "in_invoice",
                                 "company_id": self.env.company.id})
        wiz = self.env["gz.nfe.import.wizard"].create(
            {"move_id": move.id, "gz_move_provisorio": provisorio})
        return move, wiz

    def test_cancelar_remove_fatura_provisoria(self):
        """Antes: rascunho vazio sobrava a cada prévia cancelada."""
        move, wiz = self._wizard(True)
        wiz.action_cancelar()
        self.assertFalse(move.exists())

    def test_fechar_pelo_x_tambem_remove(self):
        """O vácuo de transitórios passa pelo unlink."""
        move, wiz = self._wizard(True)
        wiz.unlink()
        self.assertFalse(move.exists())

    def test_fatura_do_usuario_nunca_e_removida(self):
        """Prévia aberta pelo botão da fatura: a fatura é do usuário."""
        move, wiz = self._wizard(False)
        wiz.action_cancelar()
        self.assertTrue(move.exists())

    def test_fatura_preenchida_nao_e_removida(self):
        move, wiz = self._wizard(True)
        move.partner_id = self.dr_a
        wiz.action_cancelar()
        self.assertTrue(move.exists())

    # ── Importar XML de NFS-e passa pelas travas ────────────────────
    def test_importar_xml_de_nfse_passa_pelo_action_lancar(self):
        """Antes: ia direto ao `_lancar_nfse`, sem conferir destinatário
        nem vínculo — dois cliques, duas faturas."""
        Recebida = self.env["gz.nfe.recebida"]
        nota = Recebida.create({"chave": "NFSE2209TESTE", "tipo_documento":
                                "nfse", "company_id": self.env.company.id})
        with patch.object(type(Recebida), "action_lancar",
                          return_value="PASSOU_PELAS_TRAVAS") as lancar, \
             patch.object(type(Recebida), "_lancar_nfse",
                          side_effect=AssertionError("pulou as travas")), \
             patch.object(type(Recebida), "_gz_exigir_aproveitavel",
                          return_value=None):
            self.assertEqual(nota.action_importar_xml(),
                             "PASSOU_PELAS_TRAVAS")
        lancar.assert_called_once()
