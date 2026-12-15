# -*- coding: utf-8 -*-
"""Ausências dos profissionais — 26/09/2026. Rodar: --test-tags gz_ausencias

`conflita_com` é o que a agenda consulta ao marcar (consulta_agenda,
_check_ausencia_profissional): se ele erra, marca-se consulta com quem
está de férias — e nem o encaixe contorna uma ausência."""
from datetime import date, datetime

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_ausencias")
class TestAusencias(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Ausencia = cls.env["gz.clinica.profissional.ausencia"]
        cls.medica = cls.env["hr.employee"].create(
            {"name": "Dra. Ausência", "company_id": cls.env.company.id})
        cls.outro = cls.env["hr.employee"].create(
            {"name": "Dr. Presente", "company_id": cls.env.company.id})

    def _ferias(self, **extra):
        vals = {"profissional_id": self.medica.id, "motivo": "ferias",
                "dia_inteiro": True, "data_inicio": date(2030, 3, 10),
                "data_fim": date(2030, 3, 20)}
        vals.update(extra)
        return self.Ausencia.create(vals)

    def test_data_final_antes_da_inicial_e_recusada(self):
        with self.assertRaisesRegex(ValidationError, "data final"):
            self._ferias(data_fim=date(2030, 3, 1))

    def test_hora_final_antes_da_inicial_e_recusada(self):
        with self.assertRaisesRegex(ValidationError, "hora final"):
            self._ferias(dia_inteiro=False, motivo="pontual",
                         hora_inicio=14.0, hora_fim=9.0)

    def test_horario_fora_do_dia_e_recusado(self):
        with self.assertRaisesRegex(ValidationError, "entre 0 e 24"):
            self._ferias(dia_inteiro=False, motivo="pontual",
                         hora_inicio=8.0, hora_fim=25.0)

    def test_ferias_conflitam_com_qualquer_horario_do_periodo(self):
        ferias = self._ferias()
        self.assertEqual(self.Ausencia.conflita_com(
            self.medica, datetime(2030, 3, 15, 13, 0),
            datetime(2030, 3, 15, 13, 30)), ferias)

    def test_fora_do_periodo_nao_conflita(self):
        self._ferias()
        self.assertFalse(self.Ausencia.conflita_com(
            self.medica, datetime(2030, 3, 21, 13, 0),
            datetime(2030, 3, 21, 13, 30)))

    def test_ausencia_de_um_nao_bloqueia_outro(self):
        self._ferias()
        self.assertFalse(self.Ausencia.conflita_com(
            self.outro, datetime(2030, 3, 15, 13, 0),
            datetime(2030, 3, 15, 13, 30)))
