# -*- coding: utf-8 -*-
"""19/11/2026 (dono): os termos do sistema antigo (FR14) vão para o e-mail de arquivo, com o PDF.

Assinados em papel e sem efeito no sistema: assinado = concluído. Vermelho contra 0811y (8178459):
os dois tipos não arquivavam e o termo sem efeito ficava "em conferência" para sempre."""
import base64

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_portal_recepcao")
class TestArquivoTermosAntigos(TransactionCase):

    def test_os_dois_tipos_antigos_arquivam(self):
        for xmlid in ("gz_portal_recepcao.tipo_termo_exclusao_antigo",
                      "gz_portal_recepcao.tipo_termo_cancelamento_antigo"):
            with self.subTest(tipo=xmlid):
                self.assertTrue(self.env.ref(xmlid).gz_arquivo_email)

    def test_termo_antigo_assinado_entra_no_arquivo(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_termos.arquivo_email_corte", "2000-01-01 00:00:00")
        empresa = self.env["res.company"].create({"name": "Unidade Antiga 1911"})
        termo = self.env["gz.contrato"].create({
            "tipo_id": self.env.ref("gz_portal_recepcao.tipo_termo_exclusao_antigo").id,
            "company_id": empresa.id})
        termo.with_context(gz_contrato_interno=True).sudo().write({
            "estado": "assinado", "data_assinatura": fields.Datetime.now(),
            "pdf": base64.b64encode(b"%PDF-1.4 antigo"), "pdf_nome": "antigo.pdf"})
        self.assertIn(termo, self.env["gz.contrato"]._gz_arquivo_pendentes())
