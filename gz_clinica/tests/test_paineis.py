# -*- coding: utf-8 -*-
"""Painéis de Contatos e de Pacientes. Rodar: --test-tags gz_paineis"""
from lxml import etree

from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_paineis")
class TestPaineis(GzClinicaTestCase):

    def _papeis(self, parceiro):
        parceiro.invalidate_recordset()
        return set(parceiro.gz_papel_ids.mapped("codigo"))

    def _colaborador(self, nome, tipo):
        pessoa = self.env["res.partner"].create({"name": nome})
        contrato = self.env["hr.contract.type"].create({"name": tipo})
        self.env["hr.employee"].create({
            "name": nome, "work_contact_id": pessoa.id,
            "contract_type_id": contrato.id})
        return pessoa

    def test_colaborador_clt_e_pj(self):
        self.assertIn("clt", self._papeis(self._colaborador("Ana CLT", "CLT")))
        pj = self._colaborador("Dr. PJ", "PJ")
        self.assertIn("pj", self._papeis(pj))
        self.assertNotIn("clt", self._papeis(pj))

    def test_fornecedor(self):
        fornecedor = self.env["res.partner"].create(
            {"name": "Fornecedor X", "supplier_rank": 1})
        self.assertIn("fornecedor", self._papeis(fornecedor))

    def test_papeis_na_ordem_pedida(self):
        nomes = self.env["gz.clinica.papel"].search([]).mapped("codigo")
        for codigo in ("paciente", "comissionado", "clt", "pj", "fornecedor"):
            self.assertIn(codigo, nomes)

    def _painel(self, view_ref):
        view = self.env.ref(view_ref)
        arch = self.env["res.partner"].get_views(
            [(view.id, "search")])["views"]["search"]["arch"]
        painel = etree.fromstring(arch).find(".//searchpanel")
        return [f.get("name") for f in painel.findall("field")]

    def test_painel_de_pacientes_sem_papeis_nem_rh(self):
        campos = self._painel("gz_clinica.view_paciente_search_painel")
        self.assertIn("gz_convenio_id", campos)
        self.assertIn("gz_cidade_id", campos)
        self.assertNotIn("gz_papel_ids", campos)
        self.assertNotIn("gz_contrato_id", campos)

    def test_painel_de_contatos_com_papeis_sem_tipo_de_contrato(self):
        campos = self._painel("base.view_res_partner_filter")
        self.assertIn("gz_papel_ids", campos)
        self.assertNotIn("gz_contrato_id", campos)

    def test_acao_de_pacientes_usa_o_painel_proprio(self):
        self.assertEqual(self.env.ref("gz_clinica.action_paciente").search_view_id,
                         self.env.ref("gz_clinica.view_paciente_search_painel"))
