# -*- coding: utf-8 -*-
"""Obra ARQ, F2 (15/12/2026): a FÁBRICA do termo (`tests/fabrica.py`) — o termo "como o `gz_sign`
deixa" num lugar só. Vermelho na 19.0.2.34.0: `gz_contratos_clinica.tests.fabrica` não existia.

Rodar: --test-tags gz_f2_fabrica
"""
import base64
import hashlib

from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from . import fabrica as fabrica_termo


@tagged("post_install", "-at_install", "gz_f2_fabrica", "gz_contratos_clinica")
class TestFabricaDoTermo(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})

    def test_familia_com_termo_assinado_cobre_os_dependentes(self):
        fam = fabrica_termo.familia(self.env, n_dependentes=2, evento="inclusao")
        termo = fam.termo
        self.assertEqual(termo.estado, "assinado")
        self.assertEqual(termo.vinculo_id, fam.vinculo)
        self.assertEqual(termo.dependente_vinculo_ids, fam.vinculos_dependentes)
        self.assertEqual(termo.tipo_id, self.env.ref("gz_contratos_clinica.tipo_termo_inclusao"))
        pedido = termo.request_id
        self.assertEqual(pedido.state, "assinado")
        final = base64.b64decode(pedido.documento_assinado)
        self.assertEqual(pedido.documento_assinado_hash, hashlib.sha256(final).hexdigest())
        self.assertTrue(termo.data_assinatura)

    def test_familia_sem_termo(self):
        fam = fabrica_termo.familia(self.env, n_dependentes=1, termo_assinado=False)
        self.assertFalse(fam.termo)
        self.assertTrue(fam.vinculos_dependentes)

    def test_termo_em_assinatura_e_os_pdfs(self):
        fam = fabrica_termo.familia(self.env, n_dependentes=0, termo_assinado=False)
        pdfs = {}
        termo = fabrica_termo.termo(fam.vinculo, "adesao", estado="em_assinatura", pdfs=pdfs)
        self.assertEqual(termo.estado, "em_assinatura")
        self.assertEqual(termo.request_id.state, "enviado")
        self.assertFalse(termo.request_id.documento_assinado)
        self.assertFalse(termo.data_assinatura)
        self.assertEqual(pdfs[termo.id], base64.b64decode(termo.request_id.documento))
        assinado = fabrica_termo.termo(fam.vinculo, "adesao", efeito="executado", pdfs=pdfs)
        self.assertEqual(assinado.efeito_estado, "executado")
        self.assertEqual(pdfs[assinado.id],
                         base64.b64decode(assinado.request_id.documento_assinado))
