# -*- coding: utf-8 -*-
"""fatura_reclassificar e chatter_registrar — aceitação (21/09/2026)."""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_mcp")
class TestFerramentasP1(TransactionCase):

    def setUp(self):
        super().setUp()
        self.tool = self.env["ai.tool"]

    def _mov(self, nome, emp):
        m = self.env["account.move"].search(
            [("name", "=", nome), ("company_id", "=", emp)], limit=1)
        if not m:
            self.skipTest("base sem %s na empresa %s" % (nome, emp))
        return m

    def _aplicar(self, params):
        plano = self.tool._gz_fatura_reclassificar(params)
        self.assertTrue(plano["plano"])
        return self.tool._gz_fatura_reclassificar({"token": plano["token"]})

    # ── fatura_reclassificar ────────────────────────────────────────
    def test_gpr_nfse81_religa_ao_mesmo_pix(self):
        m = self._mov("NFSe 81", 9)
        medicina = self.env["product.product"].search(
            [("name", "=", "[REDE] Medicina")], limit=1)
        foto = self.tool._gz_reclass_foto(m)
        linha = m.invoice_line_ids.filtered(
            lambda l: l.display_type == "product")[:1]
        r = self._aplicar({
            "company_id": 9, "move_ids": [m.id], "motivo": "teste",
            "mudancas": [{"line_id": linha.id, "product_id": medicina.id}]})
        self.assertTrue(r["aplicado"])
        depois = self.tool._gz_reclass_foto(m)
        self.assertEqual(depois["total"], 1740.19)
        self.assertEqual(depois["parciais"], foto["parciais"],
                         "a conciliação tem de voltar ao MESMO pagamento")
        self.assertEqual(m.state, "posted")

    def test_for_obra_sete_faturas(self):
        nomes = ["NFe 22892", "13227", "13293", "13287", "13225", "13374",
                 "12326077"]
        moves = self.env["account.move"].search([
            ("company_id", "=", 1), ("state", "=", "posted"),
            "|", ("name", "in", nomes), ("ref", "in", nomes)])
        conta_de = self.env["account.account"].with_company(1).search(
            [("code", "=", "1.02.03.01.05")], limit=1)
        conta_para = self.env["account.account"].with_company(1).search(
            [("code", "=", "1.02.03.01.04")], limit=1)
        produto = self.env["product.product"].search(
            [("name", "=", "[INV] Obra em Andamento — Material")], limit=1)
        if len(moves) < 7 or not (conta_de and conta_para and produto):
            self.skipTest("base sem as 7 faturas da obra ou sem as contas")
        fotos = {m.id: self.tool._gz_reclass_foto(m) for m in moves}
        self._aplicar({
            "company_id": 1, "move_ids": moves.ids, "motivo": "teste obra",
            "mudancas": [{"de_account_id": conta_de.id,
                          "account_id": conta_para.id,
                          "product_id": produto.id}]})
        self.assertAlmostEqual(sum(m.amount_total for m in moves),
                               68756.43, 2)
        for m in moves:
            d = self.tool._gz_reclass_foto(m)
            self.assertEqual(d["parcelas"], fotos[m.id]["parcelas"],
                             "%s: parcelas e vencimentos iguais" % m.name)
            self.assertEqual(d["parciais"], fotos[m.id]["parciais"],
                             "%s: pagas religadas, abertas abertas" % m.name)

    def test_for_nfe7_com_nfse_autorizada_recusa(self):
        m = self._mov("NFe 00000007", 1)
        linha = m.invoice_line_ids.filtered(
            lambda l: l.display_type == "product")[:1]
        with self.assertRaisesRegex(UserError, "documento fiscal"):
            self.tool._gz_fatura_reclassificar({
                "company_id": 1, "move_ids": [m.id], "motivo": "teste",
                "mudancas": [{"line_id": linha.id, "name": "x"}]})

    def test_sem_company_id_recusa(self):
        with self.assertRaisesRegex(UserError, "company_id"):
            self.tool._gz_fatura_reclassificar({"move_ids": [1]})

    # ── chatter_registrar ───────────────────────────────────────────
    def test_diver_0019_vai_para_a_gpr(self):
        m = self._mov("DIVER/2026/09/0019", 9)
        plano = self.tool._gz_chatter_registrar({
            "company_id": 9, "documento": "DIVER/2026/09/0019",
            "corpo": "<p>teste</p>", "tipo": "pendencia"})
        self.assertIn("(GPR)", plano["empresa"])
        r = self.tool._gz_chatter_registrar({"token": plano["token"]})
        msg = self.env["mail.message"].browse(r["mensagem_id"])
        self.assertEqual((msg.model, msg.res_id), ("account.move", m.id))
        self.assertEqual(msg.gz_tipo_nota, "pendencia",
                         "etiqueta pesquisável")

    def test_documento_inexistente_lista_candidatos(self):
        with self.assertRaisesRegex(UserError, "não existe nesta empresa"):
            self.tool._gz_chatter_registrar({
                "company_id": 9, "documento": "DIVER/2026/09/9999",
                "corpo": "x"})

    def test_chatter_exige_company_id(self):
        with self.assertRaisesRegex(UserError, "company_id"):
            self.tool._gz_chatter_registrar({"documento": "X", "corpo": "x"})
