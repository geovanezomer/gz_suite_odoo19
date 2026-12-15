# -*- coding: utf-8 -*-
"""Aba Saúde, LGPD e alergia da triagem (26/09/2026)."""
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_aba_saude")
class TestAbaSaude(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls._gz_paciente("Paciente Saúde")
        cls.recepcao = cls.env["res.users"].create({
            "name": "Recepção Saúde (teste)", "login": "recepcao_saude_t",
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id,
                                  cls.env.ref("gz_clinica.group_recepcao").id])]})

    def test_alergia_da_triagem_chega_a_ficha(self):
        triagem = self.env["gz.clinica.triagem"].new({
            "paciente_id": self.paciente.id,
            "anam_alergia_penicilina": True,
            "anam_alergia_outras": "camarão"})
        triagem._gz_levar_alergias_ao_paciente()
        self.assertIn("penicilina", self.paciente.alergias)
        self.assertIn("camarão", self.paciente.alergias)
        self.assertIn("informada na triagem", self.paciente.alergias)

    def test_alergia_nao_repete_nem_apaga(self):
        self.paciente.alergias = "Penicilina (relato da mãe)"
        triagem = self.env["gz.clinica.triagem"].new({
            "paciente_id": self.paciente.id,
            "anam_alergia_penicilina": True,
            "anam_alergia_latex": True})
        triagem._gz_levar_alergias_ao_paciente()
        triagem._gz_levar_alergias_ao_paciente()
        texto = self.paciente.alergias
        self.assertTrue(texto.startswith("Penicilina (relato da mãe)"))
        self.assertEqual(texto.lower().count("penicilina"), 1)
        self.assertEqual(texto.count("látex"), 1)

    def test_recepcao_nao_le_o_historico_clinico(self):
        self.env["gz.clinica.paciente.doenca"].create({
            "paciente_id": self.paciente.id, "nome_doenca": "Hipertensão"})
        with self.assertRaises(AccessError):
            self.env["gz.clinica.paciente.doenca"].with_user(
                self.recepcao).search([]).read(["nome_doenca"])

    def test_recepcao_ve_e_registra_os_alertas(self):
        self.paciente.with_user(self.recepcao).write(
            {"alergias": "Dipirona", "medicacoes_uso_regular": "Losartana"})
        self.assertEqual(self.paciente.alergias, "Dipirona")

    def test_usuario_sem_papel_clinico_nao_le_doencas(self):
        interno = self.env["res.users"].create({
            "name": "Financeiro (teste)", "login": "fin_saude_t",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])]})
        with self.assertRaises(AccessError):
            self.env["gz.clinica.paciente.doenca"].with_user(
                interno).search([]).read(["nome_doenca"])
