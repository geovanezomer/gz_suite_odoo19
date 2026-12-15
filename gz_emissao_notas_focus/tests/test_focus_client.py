# -*- coding: utf-8 -*-
"""Validação do conteúdo baixado da Focus.

Trazido do estudo do l10n_br_nfse_focus da OCA, que valida o PDF pelos
bytes antes de gravar.

O defeito que corrige: resposta HTTP 200 com página de erro em HTML era
salva como DANFSe ou como XML da nota. O sintoma só aparecia depois — no
melhor caso quando alguém tentava abrir o anexo, no pior numa
fiscalização, já que o XML tem guarda obrigatória de cinco anos.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_emissao_notas_focus --stop-after-init
"""
from odoo.tests.common import TransactionCase
from odoo.tests import tagged

from odoo.addons.gz_emissao_notas_focus.models.focus_nfe_client import (
    FocusNFeClient,
)


@tagged('post_install', '-at_install')
class TestValidacaoConteudo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.client = FocusNFeClient.__new__(FocusNFeClient)

    # ── PDF ───────────────────────────────────────────────────────────

    def test_pdf_valido_e_aceito(self):
        conteudo = b"%PDF-1.4" + b"x" * 100 + b"\n%%EOF\n"
        self.assertTrue(self.client._e_pdf(conteudo))

    def test_pdf_sem_quebra_final_e_aceito(self):
        """Alguns geradores não põem quebra depois do %%EOF."""
        conteudo = b"%PDF-1.7" + b"y" * 100 + b"%%EOF"
        self.assertTrue(self.client._e_pdf(conteudo))

    def test_pagina_de_erro_html_nao_e_pdf(self):
        """O caso que motivou a verificação."""
        conteudo = b"<!DOCTYPE html><html><body>Erro 500</body></html>" + b" " * 50
        self.assertFalse(self.client._e_pdf(conteudo))

    def test_json_de_erro_nao_e_pdf(self):
        conteudo = b'{"erro":"nao encontrado","codigo":404}' + b" " * 20
        self.assertFalse(self.client._e_pdf(conteudo))

    def test_conteudo_vazio_nao_e_pdf(self):
        self.assertFalse(self.client._e_pdf(b""))
        self.assertFalse(self.client._e_pdf(None))

    def test_pdf_truncado_nao_passa(self):
        """Menos de 32 bytes não é documento — é resto de resposta."""
        self.assertFalse(self.client._e_pdf(b"%PDF-1.4 truncado"))

    # ── XML ───────────────────────────────────────────────────────────

    def test_xml_de_nfse_e_aceito(self):
        conteudo = b'<?xml version="1.0"?><CompNfse><Nfse/></CompNfse>'
        self.assertTrue(self.client._e_xml(conteudo))

    def test_xml_com_espaco_antes_e_aceito(self):
        conteudo = b'  \n<ConsultarNfseResposta>' + b"z" * 40 + \
            b'</ConsultarNfseResposta>'
        self.assertTrue(self.client._e_xml(conteudo))

    def test_html_com_doctype_nao_e_xml(self):
        conteudo = b"<!DOCTYPE html><html><body>Erro</body></html>" + b" " * 30
        self.assertFalse(self.client._e_xml(conteudo))

    def test_html_sem_doctype_nao_e_xml(self):
        """Página de erro de proxy costuma vir assim."""
        conteudo = b"<html><head><title>502</title></head></html>" + b" " * 30
        self.assertFalse(self.client._e_xml(conteudo))

    def test_json_nao_e_xml(self):
        conteudo = b'{"erro":"invalido"}' + b" " * 30
        self.assertFalse(self.client._e_xml(conteudo))

    def test_xml_vazio_nao_passa(self):
        self.assertFalse(self.client._e_xml(b""))
        self.assertFalse(self.client._e_xml(None))
