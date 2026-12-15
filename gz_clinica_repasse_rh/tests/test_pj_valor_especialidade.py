# -*- coding: utf-8 -*-
"""A especialidade da clínica nos valores por unidade do RH — 04/12/2026.

Vermelho sem esta ponte: `gz.pj.valor` não tem `especialidade_id`, e a linha
de especialidade só se identifica pela descrição digitada.
"""
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "gz_rh_valores")
class TestPjValorEspecialidade(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Esp = cls.env["gz.clinica.especialidade"]
        cls.ortopedia = Esp.create({"name": "Ortopedia (ponte valores)"})
        cls.vascular = Esp.create({"name": "Vascular (ponte valores)"})
        cls.ica = cls.env["res.company"].create({
            "name": "ICA ponte", "currency_id": cls.env.company.currency_id.id})
        tipo_pj = cls.env.ref("gz_addons.contract_type_pj")
        cls.jebsen = cls.env["hr.employee"].create({
            "name": "Jebsen Ponte", "company_id": cls.env.company.id,
            "contract_type_id": tipo_pj.id,
            "especialidade_id": cls.ortopedia.id})
        cls.sem_esp = cls.env["hr.employee"].create({
            "name": "Sem Especialidade Ponte",
            "company_id": cls.env.company.id, "contract_type_id": tipo_pj.id})

    def _linha(self, emp, **kw):
        vals = {"employee_id": emp.id, "company_id": self.ica.id,
                "tipo": "especialidade", "forma": "turno", "valor": 1776.32,
                "vigencia_inicio": date(2026, 1, 1)}
        vals.update(kw)
        return self.env["gz.pj.valor"].create(vals)

    def test_sugere_a_especialidade_do_cadastro(self):
        linha = self._linha(self.jebsen)
        self.assertEqual(linha.especialidade_id, self.ortopedia)
        self.assertIn("Ortopedia (ponte valores)", linha.display_name)

    def test_a_escolhida_vence_a_sugerida(self):
        linha = self._linha(self.jebsen, especialidade_id=self.vascular.id)
        self.assertEqual(linha.especialidade_id, self.vascular)

    def test_especialidade_e_obrigatoria(self):
        with self.assertRaises(ValidationError):
            self._linha(self.sem_esp)
        linha = self._linha(self.jebsen)
        with self.assertRaises(ValidationError):
            linha.especialidade_id = False

    def test_direcao_tecnica_sem_especialidade(self):
        linha = self._linha(self.jebsen, tipo="direcao_tecnica",
                            forma="mensal", valor=4300.0)
        self.assertFalse(linha.especialidade_id)

    def test_valor_vigente_por_especialidade(self):
        self._linha(self.jebsen)
        Valor = self.env["gz.pj.valor"]
        self.assertTrue(Valor.valor_vigente(
            self.jebsen, self.ica, date(2026, 12, 1), "especialidade",
            especialidade=self.ortopedia))
        self.assertFalse(Valor.valor_vigente(
            self.jebsen, self.ica, date(2026, 12, 1), "especialidade",
            especialidade=self.vascular))
