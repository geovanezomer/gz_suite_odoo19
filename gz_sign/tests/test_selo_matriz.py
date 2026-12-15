# -*- coding: utf-8 -*-
"""Filial NÃO sela com o e-CNPJ da matriz (19/10/2026, FE1 — muda o sentido de 28/09/2026).

Até a 19.0.6.13.0, sem certificado próprio valia o de outra empresa com a mesma raiz de CNPJ: em
produção só a FOR tinha certificado, e os termos de MFU e IMB saíam selados com o e-CNPJ dela.
O dono (19/10/2026): "quem assina pela empresa é individual de cada empresa". Cada uma sela só
com o próprio certificado; sem ele, o documento sai sem selo — como sempre foi com as empresas de
outra raiz."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fe1")
class TestSeloDaMatriz(TransactionCase):

    def _empresa(self, nome, cnpj, certificado=False):
        empresa = self.env["res.company"].create({"name": nome, "vat": cnpj})
        valores = {"gz_cert_estado": "valido" if certificado else "nenhum"}
        if certificado:
            valores["gz_cert_arquivo"] = "UEZY"      # existe (o selo de verdade: test_e1_*)
            # FE2: a situação válida inclui o CNPJ lido do certificado = o do cadastro (na linha de
            # base `e1` o campo não existe: os testes falham pela asserção, não pelo campo)
            if "gz_cert_cnpj" in empresa._fields:
                valores["gz_cert_cnpj"] = "".join(c for c in cnpj if c.isdigit())
        empresa.sudo().write(valores)
        return empresa

    def test_filial_sem_certificado_nao_usa_o_da_matriz(self):
        self._empresa("Matriz Selo", "11.222.333/0001-81", certificado=True)
        filial = self._empresa("Filial Selo", "11.222.333/0002-62")
        self.assertFalse(filial._gz_empresa_do_selo(),
                         "filial sem certificado sai sem selo — nunca com o da matriz")

    def test_outra_pessoa_juridica_nunca_empresta(self):
        self._empresa("Outra Com Certificado", "44.555.666/0001-81", certificado=True)
        sozinha = self._empresa("Sem Certificado", "77.888.999/0001-81")
        self.assertFalse(sozinha._gz_empresa_do_selo())

    def test_certificado_proprio_sela(self):
        self._empresa("Matriz Dois", "12.345.678/0001-95", certificado=True)
        filial = self._empresa("Filial Com Proprio", "12.345.678/0002-76", certificado=True)
        self.assertEqual(filial._gz_empresa_do_selo(), filial)
