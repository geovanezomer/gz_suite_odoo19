# -*- coding: utf-8 -*-
"""Família pelo vínculo, encaixe e UC — 22/09/2026.

Cada teste FALHA contra o código anterior. Rodar: --test-tags gz_familia
"""
from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_familia")
class TestFamiliaVinculo(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (família)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0,
            "valor_dependente": 18.0})
        # Titular e dependente COM CPF: o caso real que o `parent_id`
        # quebrava (o Odoo copiava o CPF do pai para o filho).
        cls.titular = cls._gz_paciente("Titular CPF", vat="529.982.247-25")
        cls.dependente = cls._gz_paciente("Dependente CPF",
                                          vat="111.444.777-35")
        cls.v_tit = cls.Vinculo.create({
            "paciente_id": cls.titular.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-777"})

    def _vincular_dependente(self):
        return self.Vinculo.create({
            "paciente_id": self.dependente.id,
            "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente",
            "titular_id": self.titular.id,
            "numero_identificacao": "UC-777"})

    # ── Família ─────────────────────────────────────────────────────
    def test_vincular_nao_mexe_no_cpf_de_ninguem(self):
        self._vincular_dependente()
        self.assertEqual(self.dependente.vat, "111.444.777-35")
        self.assertEqual(self.titular.vat, "529.982.247-25")
        self.assertFalse(self.dependente.parent_id)

    def test_familia_vem_do_vinculo(self):
        self._vincular_dependente()
        self.assertIn(self.dependente, self.titular.gz_dependente_ids)
        self.assertEqual(self.dependente.gz_titular_familia_id, self.titular)
        self.assertEqual(set(self.dependente.gz_familia_ids()),
                         {self.titular.id, self.dependente.id})

    def test_titular_sai_dependentes_saem_junto(self):
        """Antes: só o titular caía; os dependentes seguiam 'válidos'."""
        dep = self._vincular_dependente()
        self.v_tit.ativo = False
        self.assertFalse(dep.ativo)
        self.assertFalse(self.titular.gz_dependente_ids)

    def test_dependente_proprio_em_outro_convenio_nao_cai(self):
        outro = self.env["res.partner"].create({
            "name": "Outro convênio", "is_company": True,
            "is_convenio": True})
        proprio = self.Vinculo.create({
            "paciente_id": self.dependente.id, "convenio_id": outro.id,
            "numero_identificacao": "CART-1"})
        self._vincular_dependente()
        self.v_tit.ativo = False
        self.assertTrue(proprio.ativo)

    # ── UC ──────────────────────────────────────────────────────────
    def test_pessoas_pelo_valor_usa_preco_do_dependente(self):
        """Antes: R$ 72 ÷ 36 = 2 pessoas numa família de 3 em dia."""
        conta = self.env["gz.clinica.uc"]._gz_pessoas_pelo_valor
        self.assertEqual(conta(72.0, 36.0, 18.0), 3)
        self.assertEqual(conta(36.0, 36.0, 18.0), 1)
        self.assertEqual(conta(108.0, 36.0, 36.0), 3)

    # ── Encaixe ─────────────────────────────────────────────────────
    def _consulta(self, paciente, **extra):
        vals = {"paciente_id": paciente.id,
                "profissional_id": self.medico.id,
                "data_hora": self.quando, "duracao_minutos": 30}
        vals.update(extra)
        return self.env["gz.clinica.consulta"].create(vals)

    def setUp(self):
        super().setUp()
        # A checagem de disponibilidade vem da base: ligada, a PRIMEIRA
        # consulta já falharia (médico sem horários) e o teste negativo
        # passaria pelo motivo errado.
        self.env.company.gz_validar_agenda_profissional = False

    def test_encaixe_no_mesmo_horario_com_motivo(self):
        """Antes: recusado mesmo com motivo — o conflito do profissional
        ignorava o encaixe."""
        self.medico = self.env["hr.employee"].create(
            {"name": "Dr. Encaixe", "is_profissional_saude": True})
        self.quando = fields.Datetime.add(fields.Datetime.now(), days=3)
        self._consulta(self.titular)
        encaixe = self._consulta(self.dependente, is_encaixe=True,
                                 encaixe_motivo="Dor aguda")
        self.assertTrue(encaixe)

    def test_sem_encaixe_continua_recusando(self):
        self.medico = self.env["hr.employee"].create(
            {"name": "Dr. Cheio", "is_profissional_saude": True})
        self.quando = fields.Datetime.add(fields.Datetime.now(), days=3)
        self._consulta(self.titular)
        with self.assertRaisesRegex(ValidationError,
                                    "já tem consulta neste horário"):
            self._consulta(self.dependente)
