# -*- coding: utf-8 -*-
"""Decisões de 23/09/2026 — configuração, exclusão e guarda de dados.

Rodar: --test-tags gz_decisoes
"""
from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_decisoes")
class TestDecisoes2309(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.gz_validar_agenda_profissional = False
        grupos = lambda *xs: [(6, 0, [cls.env.ref(x).id for x in xs])]
        cls.recepcao = cls.env["res.users"].create({
            "name": "Recepção 2309", "login": "recepcao_2309",
            "group_ids": grupos("base.group_user", "gz_clinica.group_recepcao")})
        cls.gestor = cls.env["res.users"].create({
            "name": "Adm. clínica 2309", "login": "gestor_2309",
            "group_ids": grupos("base.group_user", "gz_clinica.group_gestor")})
        cls.autorizado = cls.env["res.users"].create({
            "name": "Autorizado 2309", "login": "config_2309",
            "group_ids": grupos("base.group_user",
                                "gz_clinica.group_configuracao")})
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. 2309", "is_profissional_saude": True})

    def test_admin_tem_a_configuracao(self):
        self.assertTrue(self.env.ref("base.group_system").implied_ids.filtered(
            lambda g: g == self.env.ref("gz_clinica.group_configuracao")))

    def test_gestor_nao_altera_preco_de_procedimento(self):
        with self.assertRaises(AccessError):
            self.env["gz.clinica.especialidade"].with_user(self.gestor).create(
                {"name": "Especialidade do gestor"})

    def test_quem_o_admin_autorizou_altera(self):
        esp = self.env["gz.clinica.especialidade"].with_user(
            self.autorizado).create({"name": "Especialidade autorizada"})
        self.assertTrue(esp)

    def _consulta(self, paciente):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id, "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=4),
            "duracao_minutos": 30})

    def test_recepcao_exclui_consulta_agendada(self):
        consulta = self._consulta(self._gz_paciente("Desmarcado 2309"))
        consulta.with_user(self.recepcao).unlink()
        self.assertFalse(consulta.exists())

    def test_paciente_com_falta_nao_se_exclui(self):
        """Antes só atendimento realizado protegia; falta e agendamento
        deixavam apagar o cadastro inteiro."""
        paciente = self._gz_paciente("Faltoso 2309")
        self._consulta(paciente)
        with self.assertRaisesRegex(UserError, "arquiv|Arquiv"):
            paciente.unlink()
