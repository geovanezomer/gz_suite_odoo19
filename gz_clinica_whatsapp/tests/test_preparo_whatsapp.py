# -*- coding: utf-8 -*-
"""Preparo dos exames por WhatsApp e hora no fuso certo (26/09/2026)."""
from datetime import datetime

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_preparo_whatsapp")
class TestPreparoWhatsapp(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env.company.partner_id.tz = "America/Sao_Paulo"
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Ana Preparo", "is_paciente": True})
        cls.prof = cls.env["hr.employee"].create({"name": "Dr. Preparo"})
        tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1)
        cls.consulta = cls.env["gz.clinica.consulta"].create({
            "paciente_id": cls.paciente.id, "profissional_id": cls.prof.id,
            "tipo_consulta_id": tipo.id, "company_id": cls.env.company.id,
            # 12:38 UTC = 09:38 em Brasília. Data LONGE no futuro: a de
            # 28/09/2026 virou passado no próprio dia e o agendamento foi
            # recusado (bomba-relógio, bateria de 28/09/2026).
            "data_hora": datetime(2030, 3, 15, 12, 38)})
        cls.regra = cls.env.ref("gz_clinica_whatsapp.rule_preparo_exames")
        cls.glicose = cls.env.ref("gz_clinica.exame_glicose")

    def _pedir(self, exame):
        return self.env["gz.clinica.exame"].create({
            "paciente_id": self.paciente.id, "tipo_exame": "Exames",
            "consulta_id": self.consulta.id,
            "item_ids": [(0, 0, {"catalogo_id": exame.id})]})

    def test_regra_nasce_desativada_e_clinica(self):
        self.assertFalse(self.regra.active)
        self.assertTrue(self.regra.is_clinical_content)
        self.assertTrue(self.regra.somente_com_preparo)

    def test_sem_preparo_a_regra_nao_se_aplica(self):
        self.regra.active = True
        self.glicose.jejum_horas = 0
        self._pedir(self.glicose)
        ok, motivo = self.regra._matches_consulta(self.consulta)
        self.assertFalse(ok)
        self.assertIn("preparo", motivo)

    def test_com_preparo_a_mensagem_leva_o_jejum(self):
        self.regra.active = True
        self.glicose.jejum_horas = 8
        self._pedir(self.glicose)
        ok, _motivo = self.regra._matches_consulta(self.consulta)
        self.assertTrue(ok)
        contexto = self.regra._render_context(self.consulta)
        self.assertIn("Jejum de 8 horas", contexto["preparo"])

    def test_pedido_cancelado_nao_conta(self):
        self.glicose.jejum_horas = 8
        pedido = self._pedir(self.glicose)
        pedido.estado = "cancelado"
        self.assertFalse(self.consulta._gz_preparo_exames())

    def test_hora_da_mensagem_no_fuso_da_clinica(self):
        contexto = self.regra._render_context(self.consulta)
        self.assertEqual(contexto["hora"], "09:38")
        self.assertEqual(contexto["data"], "15/03/2030")
