# -*- coding: utf-8 -*-
"""A fatura da NFS-e fecha no LÍQUIDO, não no bruto.

Defeito corrigido em 06/09/2026: retenções (IRRF, INSS, PIS/COFINS/
CSLL) iam só para o chatter e a fatura nascia pelo bruto. O extrato
trazia o líquido, e a diferença ficava em aberto na conta a pagar.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_mcp")
class TestNfseRetencao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Nota = cls.env["gz.nfe.recebida"]
        cls.parceiro = cls.env["res.partner"].create({
            "name": "Prestador Retencao", "vat": "80727977000144"})
        # Precisa de diário de compras.
        cls.env["account.journal"].search([
            ("type", "=", "purchase"),
            ("company_id", "=", cls.env.company.id)], limit=1) or \
            cls.env["account.journal"].create({
                "name": "Compras T", "code": "CPT", "type": "purchase",
                "company_id": cls.env.company.id})

    def _nota(self, sufixo, **extra):
        vals = {
            "chave": "NFSE" + str(sufixo).zfill(40),
            "company_id": self.env.company.id,
            "partner_id": self.parceiro.id,
            "emitente_cnpj": "80727977000144",
            "emitente_nome": "Prestador Retencao",
            "valor_total": 10000.0,
            "tipo_documento": "nfse",
            "situacao": "autorizada",
        }
        vals.update(extra)
        return self.Nota.create(vals)

    def test_sem_retencao_fatura_igual_bruto(self):
        n = self._nota(1)
        n._lancar_nfse()
        self.assertTrue(n.move_id)
        self.assertEqual(len(n.move_id.invoice_line_ids), 1)
        self.assertAlmostEqual(n.move_id.amount_total, 10000.0, 2)

    def test_com_retencao_fatura_igual_liquido(self):
        n = self._nota(2,
                       tem_retencao=True,
                       retencao_irrf=150.0,
                       retencao_inss=1100.0,
                       retencao_csll=100.0,
                       retencao_pis=65.0,
                       retencao_cofins=300.0)
        n._lancar_nfse()
        m = n.move_id
        # 1 linha do serviço + 5 de retenção
        self.assertEqual(len(m.invoice_line_ids), 6)
        # Total = bruto − retenções = 10000 − 1715 = 8285
        self.assertAlmostEqual(m.amount_total, 8285.0, 2,
                               "Fatura deve fechar no líquido.")
        negativas = m.invoice_line_ids.filtered(lambda l: l.price_unit < 0)
        self.assertEqual(len(negativas), 5)
        self.assertAlmostEqual(
            sum(negativas.mapped("price_unit")), -1715.0, 2)

    def test_retencao_zerada_nao_gera_linha(self):
        n = self._nota(3, tem_retencao=True, retencao_irrf=150.0,
                       retencao_inss=0.0)
        n._lancar_nfse()
        # Só serviço + IRRF
        self.assertEqual(len(n.move_id.invoice_line_ids), 2)
        self.assertAlmostEqual(n.move_id.amount_total, 9850.0, 2)
