# -*- coding: utf-8 -*-
"""Documentos clínicos são imutáveis (CFM 1.821/2007, LGPD) — 26/09/2026.
Rodar: --test-tags gz_documentos_clinicos

Atestado emitido, termo assinado e histórico de saúde não se editam nem
se apagam: corrige-se emitindo outro, revogando ou mudando o status. Os
dois ficam no prontuário."""
import base64
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_documentos_clinicos")
class TestDocumentosClinicos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta (documentos)", "tipo": "medica"})
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente (documentos)", "is_paciente": True,
            "data_nascimento": date(1980, 5, 10)})
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Documentos", "company_id": cls.company.id})

    def _consulta_em_atendimento(self):
        """Pelo fluxo de verdade, como o test_maquina_estados."""
        c = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "tipo_consulta_id": self.tipo.id,
            "company_id": self.company.id})
        c.action_fazer_checkin()
        if c.estado == "sala_espera":
            c.action_chamar_para_triagem()
        c.action_iniciar_triagem()
        c.action_concluir_triagem()
        c.action_chamar_paciente()
        return c

    # ── Atestado ──────────────────────────────────────────────────────
    def _atestado(self, consulta):
        return self.env["gz.clinica.atestado"].create({
            "paciente_id": self.paciente.id, "consulta_id": consulta.id,
            "profissional_id": self.medico.id, "dias_afastamento": 2})

    def test_atestado_de_consulta_finalizada_nao_se_edita(self):
        consulta = self._consulta_em_atendimento()
        atestado = self._atestado(consulta)
        consulta.action_finalizar_atendimento()
        with self.assertRaisesRegex(UserError, "não pode mais ser editado"):
            atestado.dias_afastamento = 10

    def test_atestado_em_atendimento_ainda_se_corrige(self):
        consulta = self._consulta_em_atendimento()
        atestado = self._atestado(consulta)
        atestado.dias_afastamento = 3
        self.assertEqual(atestado.dias_afastamento, 3)

    def test_atestado_nunca_se_apaga(self):
        atestado = self._atestado(self._consulta_em_atendimento())
        with self.assertRaisesRegex(UserError, "Não é possível deletar"):
            atestado.unlink()

    # ── Consentimento ─────────────────────────────────────────────────
    def _termo(self):
        return self.env["gz.clinica.consentimento"].create({
            "paciente_id": self.paciente.id,
            "descricao": "Extração do dente 38 (documentos)"})

    def test_termo_so_se_assina_com_o_documento(self):
        with self.assertRaisesRegex(UserError, "Anexe o termo assinado"):
            self._termo().action_assinar()

    def test_termo_assinado_nao_se_altera_nem_se_apaga(self):
        termo = self._termo()
        termo.write({"arquivo": base64.b64encode(b"%PDF-1.4 termo"),
                     "arquivo_nome": "termo.pdf"})
        termo.action_assinar()
        with self.assertRaisesRegex(UserError, "não se altera"):
            termo.descricao = "Outro procedimento"
        with self.assertRaisesRegex(UserError, "não se apaga"):
            termo.unlink()

    def test_termo_em_rascunho_se_corrige(self):
        termo = self._termo()
        termo.descricao = "Extração do dente 48 (documentos)"
        self.assertIn("48", termo.descricao)

    # ── Histórico de saúde ────────────────────────────────────────────
    def test_doenca_registrada_nao_se_apaga(self):
        doenca = self.env["gz.clinica.paciente.doenca"].create(
            {"paciente_id": self.paciente.id, "nome_doenca": "Hipertensão"})
        with self.assertRaisesRegex(UserError, "não se apaga"):
            doenca.unlink()

    def test_vacina_registrada_nao_se_apaga(self):
        vacina = self.env["gz.clinica.paciente.vacina"].create({
            "paciente_id": self.paciente.id, "nome_vacina": "Tétano",
            "data_aplicacao": date(2025, 1, 10)})
        with self.assertRaisesRegex(UserError, "não se apaga"):
            vacina.unlink()
