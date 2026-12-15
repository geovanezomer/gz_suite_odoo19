# -*- coding: utf-8 -*-
"""B2 (0811r): profissional PJ sem a empresa (PJ) — o campo é do gz_addons, a verificação também."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_pendencias")
class TestPendenciasPj(TransactionCase):

    def test_pj_sem_empresa_aparece(self):
        pj = self.env.ref("gz_addons.contract_type_pj")
        self.env["hr.employee"].sudo().create({
            "name": "PJ sem empresa (B2 addons)", "contract_type_id": pj.id,
            "company_id": self.env.company.id})
        item = {i["chave"]: i for i in self.env.company._gz_pendencias_lista()}.get(
            "profissionais.pj_sem_empresa")
        self.assertTrue(item)
        self.assertEqual(item["acao"], "hr.open_view_employee_list_my")
