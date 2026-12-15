# -*- coding: utf-8 -*-
"""Arquivar = sair do convênio — auditoria de 24/09/2026.
Rodar: --test-tags gz_arquivamento
"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_arquivamento")
class TestArquivamento(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (arquivo)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0,
            "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Livre", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10,
            "trocas_periodo_meses": 12,
            # Este arquivo testa ARQUIVAMENTO, não a quarentena (que tem
            # os próprios testes): sem ela, o dependente pode voltar.
            "quarentena_reinclusao_dias": 0})

    def setUp(self):
        super().setUp()
        self.env.company.gz_arquivar_ao_sair = True
        self.titular = self._gz_paciente("Titular Arquivo")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-ARQ"})

    def _dependente(self, nome):
        pessoa = self._gz_paciente(nome)
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-ARQ"})

    def test_arquivar_na_tela_com_convenio_ativo_e_recusado(self):
        with self.assertRaisesRegex(UserError, "Cancelar contrato"):
            self.titular.action_archive()
        self.assertTrue(self.titular.active)

    def test_dependente_que_sai_e_arquivado_e_volta_desarquivado(self):
        dep = self._dependente("Filha Arquivo")
        dep.ativo = False
        self.assertFalse(dep.paciente_id.active, "Saiu: arquivado")
        dep.ativo = True
        self.assertTrue(dep.paciente_id.active, "Voltou: desarquivado")
        self.assertEqual(dep.data_adesao,
                         fields.Date.context_today(dep),
                         "Reinclusão reinicia a data de adesão")

    def test_titular_que_cancela_leva_os_dependentes(self):
        dep = self._dependente("Filho Arquivo")
        self.v_tit.ativo = False
        self.assertFalse(self.titular.active)
        self.assertFalse(dep.paciente_id.active)

    def test_com_outro_convenio_ativo_nao_arquiva(self):
        outro = self.env["res.partner"].create({
            "name": "Outro convênio", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 10.0})
        dep = self._dependente("Com dois convênios")
        self.Vinculo.create({
            "paciente_id": dep.paciente_id.id, "convenio_id": outro.id,
            "numero_identificacao": "UC-OUTRO"})
        dep.ativo = False
        self.assertTrue(dep.paciente_id.active)

    def test_opcao_desligada_nao_arquiva(self):
        self.env.company.gz_arquivar_ao_sair = False
        dep = self._dependente("Sem arquivar")
        dep.ativo = False
        self.assertTrue(dep.paciente_id.active)

    def test_desarquivar_na_tela_nao_reativa_convenio(self):
        dep = self._dependente("Particular depois")
        dep.ativo = False
        dep.paciente_id.action_unarchive()
        self.assertTrue(dep.paciente_id.active)
        self.assertFalse(dep.ativo, "Volta como particular, sem convênio")
