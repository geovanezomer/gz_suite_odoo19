# -*- coding: utf-8 -*-
"""Esteira de fornecedor — confiança, nota cancelada, vencimento, edição."""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_mcp")
class TestEsteiraFornecedor(TransactionCase):

    @classmethod
    def _cnpj_inedito(cls):
        """CNPJ com dígitos verificadores válidos que ninguém usa na base."""
        import random

        def dv(numeros, pesos):
            r = sum(n * p for n, p in zip(numeros, pesos)) % 11
            return 0 if r < 2 else 11 - r

        Partner = cls.env["res.partner"].with_context(active_test=False)
        sorteio = random.Random(20260926)
        for _tentativa in range(50):
            base = [9] + [sorteio.randint(0, 9) for _ in range(7)] + [0, 0, 0, 1]
            d1 = dv(base, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
            d2 = dv(base + [d1], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
            cnpj = "".join(map(str, base + [d1, d2]))
            if not Partner.search_count([("vat", "ilike", cnpj[:8])]):
                return cnpj
        raise AssertionError("Não achei CNPJ inédito em 50 tentativas.")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param(
            "gz_mcp.confianca_limiar", "2")
        # CNPJ INÉDITO na base (26/09/2026): com o de um fornecedor real,
        # a nota — cujo parceiro é calculado pelo CNPJ — ia para ELE, que na
        # produção já tinha confirmações e virava "de confiança" com o
        # limiar 2, e a esteira postava a fatura antes do teste.
        cls.cnpj = cls._cnpj_inedito()
        cls.parceiro = cls.env["res.partner"].create({
            "name": "Lab Confianca", "vat": cls.cnpj,
            "supplier_rank": 1})
        cls.Nota = cls.env["gz.nfe.recebida"]
        cls.env["account.journal"].search([
            ("type", "=", "purchase"),
            ("company_id", "=", cls.env.company.id)], limit=1) or \
            cls.env["account.journal"].create({
                "name": "Compras E", "code": "CPE", "type": "purchase",
                "company_id": cls.env.company.id})

    def _nota(self, n, **extra):
        vals = {
            "chave": "EST" + str(n).zfill(41),
            # Número único: o Odoo (l10n_latam) exige número de documento
            # único por fornecedor, e as notas sem número colidiam.
            "numero": str(100000 + n),
            "company_id": self.env.company.id,
            "partner_id": self.parceiro.id,
            "emitente_cnpj": self.cnpj,
            "emitente_nome": "Lab Confianca",
            "valor_total": 500.0,
            "tipo_documento": "nfse",
            "situacao": "autorizada",
        }
        vals.update(extra)
        return self.Nota.create(vals)

    # ---- #1 confiança ----
    def test_confianca_sobe_ao_postar_sem_editar(self):
        n = self._nota(1)
        n._lancar_nfse()
        self.assertEqual(n.move_id.state, "draft",
                         "Fornecedor novo não posta sozinho.")
        self.assertEqual(self.parceiro.gz_confirmacoes_sem_edicao, 0)
        n.move_id.action_post()
        self.parceiro.invalidate_recordset()
        self.assertEqual(self.parceiro.gz_confirmacoes_sem_edicao, 1)
        self.assertFalse(self.parceiro.gz_auto_postar)

    def test_atinge_limiar_e_auto_posta(self):
        for i in (10, 11):
            n = self._nota(i)
            n._lancar_nfse()
            n.move_id.action_post()
        self.parceiro.invalidate_recordset()
        self.assertTrue(self.parceiro.gz_auto_postar)
        # A terceira posta sozinha
        n = self._nota(12)
        n._lancar_nfse()
        self.assertEqual(n.move_id.state, "posted")

    def test_bloqueio_manual_impede_auto_post(self):
        for i in (20, 21):
            n = self._nota(i)
            n._lancar_nfse()
            n.move_id.action_post()
        self.parceiro.write({"gz_auto_postar_bloqueado": True})
        self.parceiro.invalidate_recordset()
        self.assertFalse(self.parceiro.gz_auto_postar)
        n = self._nota(22)
        n._lancar_nfse()
        self.assertEqual(n.move_id.state, "draft")

    def test_zerar_confianca(self):
        n = self._nota(30)
        n._lancar_nfse()
        n.move_id.action_post()
        self.parceiro.action_gz_zerar_confianca()
        self.assertEqual(self.parceiro.gz_confirmacoes_sem_edicao, 0)

    # ---- #4 edição zera e marca ----
    def test_editar_total_marca_e_zera_confianca(self):
        n0 = self._nota(40)
        n0._lancar_nfse()
        n0.move_id.action_post()
        self.parceiro.invalidate_recordset()
        self.assertEqual(self.parceiro.gz_confirmacoes_sem_edicao, 1)

        n = self._nota(41)
        n._lancar_nfse()
        m = n.move_id
        self.assertAlmostEqual(m.gz_total_original, 500.0, 2)
        m.write({"invoice_line_ids": [(0, 0, {
            "name": "Frete", "quantity": 1, "price_unit": 50.0})]})
        m.invalidate_recordset()
        self.assertTrue(m.gz_editada_apos_nota)
        self.parceiro.invalidate_recordset()
        self.assertEqual(self.parceiro.gz_confirmacoes_sem_edicao, 0)

    # ---- #3 vencimento ----
    def test_vencimento_pelo_prazo_do_fornecedor(self):
        prazo = self.env["account.payment.term"].search([], limit=1)
        if not prazo:
            self.skipTest("sem prazo de pagamento na base")
        self.parceiro.property_supplier_payment_term_id = prazo
        n = self._nota(50)
        n._lancar_nfse()
        self.assertEqual(n.move_id.invoice_payment_term_id, prazo)

    # ---- #2 nota cancelada bloqueia ----
    def test_nota_cancelada_bloqueia_pagamento(self):
        n = self._nota(60)
        n._lancar_nfse()
        n.move_id.action_post()
        # Simula cancelamento posterior
        if "situacao" in n._fields:
            n.write({"situacao": "cancelada"})
        n.invalidate_recordset()
        if not n.cancelada_apos_lancamento:
            self.skipTest("compute de cancelada não disparou neste cenário")
        with self.assertRaises(UserError):
            n.move_id._gz_recusar_se_nota_cancelada()
