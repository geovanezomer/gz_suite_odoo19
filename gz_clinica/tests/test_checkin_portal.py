# -*- coding: utf-8 -*-
"""Check-in pelo portal, com janela de horário.

**Decidido em 30/08/2026: apenas horário, sem cerca geográfica.**

O totem resolve a presença por estar fisicamente na clínica. O portal
não tem esse âncora — sem regra, alguém faria check-in de casa às 6h e
a recepção chamaria quem não veio.

Cerca geográfica exige permissão de localização, falha em prédio com
sinal ruim, e recusaria quem estacionou a duas quadras. A janela
resolve o mesmo problema sem pedir permissão nenhuma.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import UserError


@tagged("post_install", "-at_install", "gz_checkin_portal")
class TestCheckinPortal(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.write({
            "gz_portal_checkin_ativo": True,
            "gz_portal_checkin_antes_min": 30,
            "gz_portal_checkin_depois_min": 60,
        })
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Pac Checkin Portal (teste)", "is_paciente": True})
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Prof CP (teste)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo CP (teste)"})

    def _consulta(self, minutos=0, estado="agendada"):
        """Cria no futuro e recua pelo SQL quando `minutos` é negativo.

        O modelo recusa agendar no passado — regra correta: ninguém
        marca consulta para ontem. Mas testar o ATRASO exige uma
        consulta cujo horário já passou, e é o que a recepção vê todo
        dia.
        """
        if minutos < 0:
            consulta = self.env["gz.clinica.consulta"].create({
                "paciente_id": self.paciente.id,
                "profissional_id": self.prof.id,
                "tipo_consulta_id": self.tipo.id,
                "estado": estado,
                "data_hora": fields.Datetime.now() + timedelta(hours=2),
                "company_id": self.empresa.id,
            })
            self.env.cr.execute(
                "UPDATE gz_clinica_consulta SET data_hora = %s "
                "WHERE id = %s",
                (fields.Datetime.now() + timedelta(minutes=minutos),
                 consulta.id))
            consulta.invalidate_recordset()
            return consulta
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "estado": estado,
            "data_hora": fields.Datetime.now() + timedelta(minutes=minutos),
            "company_id": self.empresa.id,
        })

    # ══════════════════════════════════════════════════════════════════
    def test_dentro_da_janela_pode(self):
        self.assertTrue(self._consulta(minutos=20).gz_portal_pode_checkin)

    def test_cedo_demais_nao_pode(self):
        """Sem a janela, alguém faria check-in de casa na véspera e a
        recepção chamaria quem não veio."""
        consulta = self._consulta(minutos=180)
        self.assertFalse(consulta.gz_portal_pode_checkin)
        self.assertIn("30", consulta.gz_portal_checkin_motivo)

    def test_atrasado_demais_nao_pode(self):
        """Passado o limite, a decisão de atender é da recepção."""
        consulta = self._consulta(minutos=-120)
        self.assertFalse(consulta.gz_portal_pode_checkin)
        self.assertIn("recepção", consulta.gz_portal_checkin_motivo)

    def test_atraso_dentro_do_limite_ainda_pode(self):
        self.assertTrue(self._consulta(minutos=-30).gz_portal_pode_checkin)

    def test_ja_em_sala_de_espera_nao_mostra_botao(self):
        """Silêncio de propósito: quem já passou pela recepção sabe
        disso, e explicar seria ruído."""
        consulta = self._consulta(minutos=10, estado="sala_espera")
        self.assertFalse(consulta.gz_portal_pode_checkin)
        self.assertFalse(consulta.gz_portal_checkin_motivo)

    def test_desativado_na_empresa_nao_pode(self):
        self.empresa.gz_portal_checkin_ativo = False
        consulta = self._consulta(minutos=10)
        self.assertFalse(consulta.gz_portal_pode_checkin)
        self.empresa.gz_portal_checkin_ativo = True

    def test_janela_e_configuravel(self):
        """A distância que os associados percorrem varia entre as
        unidades."""
        self.empresa.gz_portal_checkin_antes_min = 240
        consulta = self._consulta(minutos=180)
        consulta.invalidate_recordset(["gz_portal_pode_checkin"])
        self.assertTrue(consulta.gz_portal_pode_checkin)
        self.empresa.gz_portal_checkin_antes_min = 30

    # ══════════════════════════════════════════════════════════════════
    def test_fazer_checkin_muda_o_estado(self):
        consulta = self._consulta(minutos=10)
        consulta.gz_portal_fazer_checkin()
        self.assertEqual(consulta.estado, "sala_espera")

    def test_fora_da_janela_recusa_com_motivo(self):
        consulta = self._consulta(minutos=300)
        with self.assertRaises(UserError):
            consulta.gz_portal_fazer_checkin()

    def test_reusa_a_validacao_de_beneficio(self):
        """Escrever um caminho próprio faria o portal ter regras
        diferentes das da recepção — e a divergência apareceria como o
        associado entrando na fila com carteirinha vencida.
        """
        self.empresa.gz_checkin_bloqueia_sem_beneficio = True
        convenio = self.env["res.partner"].create({
            "name": "Coop CP (teste)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": self.paciente.id, "convenio_id": convenio.id,
            "numero_identificacao": "CP1", "ativo": False})
        consulta = self._consulta(minutos=10)
        with self.assertRaises(UserError):
            consulta.gz_portal_fazer_checkin()
        self.empresa.gz_checkin_bloqueia_sem_beneficio = False
