# -*- coding: utf-8 -*-
"""A mensagem de autorização sai COM os anexos, venha de onde vier (02/10/2026).

A NFS-e 13 da GPR foi autorizada pelo webhook da Focus, que roda como
USUÁRIO PÚBLICO: o PDF e o XML foram baixados e gravados na fatura, mas o
Odoo desligou os dois da mensagem (usuário externo não anexa arquivos)."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_nfse_chatter")
class TestChatterAutorizada(TransactionCase):

    def test_webhook_como_usuario_publico_mantem_os_anexos(self):
        cliente = self.env["res.partner"].create({"name": "Tomador Chatter"})
        fatura = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": cliente.id,
            "invoice_line_ids": [(0, 0, {"name": "Serviço", "quantity": 1, "price_unit": 10.0})]})
        publico = self.env.ref("base.public_user")
        como_webhook = fatura.with_user(publico).sudo()
        pdf = como_webhook._gz_anexar("NFSe_13.pdf", b"%PDF-1.4 teste", "application/pdf")
        xml = como_webhook._gz_anexar("NFSe_13_edi.xml", b"<NFSe/>", "application/xml")
        como_webhook._gz_chatter_autorizada({"codigo_verificacao": "ABC"}, "13", [], [pdf.id, xml.id])
        mensagem = fatura.message_ids.filtered(lambda m: "autorizada" in (m.body or ""))[:1]
        self.assertTrue(mensagem)
        self.assertEqual(set(mensagem.attachment_ids.ids), {pdf.id, xml.id},
                         "os anexos ficam na mensagem, mesmo vindo do webhook")

    def test_autorizada_nunca_fica_sem_referencia(self):
        """NFS-e 39 da ICARÁ (02/10/2026): o webhook achou a fatura pela
        referência RESERVADA e autorizou; a gravação da referência pelo
        "Enviar", concorrente, foi desfeita — e o cancelamento travou."""
        from unittest.mock import patch
        cliente = self.env["res.partner"].create({"name": "Tomador Ref"})
        fatura = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": cliente.id,
            "invoice_line_ids": [(0, 0, {"name": "Serviço", "quantity": 1, "price_unit": 10.0})]})
        fatura.sudo().write({"l10n_br_fiscal_ref_seq": "NFS000104-000002",
                             "l10n_br_fiscal_ref": False})
        Move = type(fatura)
        with patch.object(Move, "_gz_baixar_pdf_fiscal", return_value=(None, None)), \
                patch.object(Move, "_gz_baixar_xml_fiscal", return_value=(None, None, None)):
            fatura._process_fiscal_authorized(None, {"numero": "39", "codigo_verificacao": "X"})
        self.assertEqual(fatura.l10n_br_fiscal_state, "authorized")
        self.assertEqual(fatura.l10n_br_fiscal_ref, "NFS000104-000002",
                         "a reserva vira a referência: dá para cancelar e consultar")
