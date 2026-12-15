# -*- coding: utf-8 -*-
"""Tarefa E (onda 1, C12 / BUG-06): o termo de INCLUSÃO assinado depois de o titular ganhar
falecimento (informado ou confirmado) não vale como inclusão: o efeito fica "falhou", com a frase
("Transferir titularidade") e a atividade ao responsável — sem erro 500 e sem perder a assinatura.

`test_*_falha*` falham no main 959b622 (o efeito só registrava a nota e ficava "executado").
Etiqueta `gz_o1e`."""
from datetime import timedelta

from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_termos import _ligar_termos

CPF_TIT = "529.982.247-25"
CPF_DEP = "168.995.350-09"


@tagged("post_install", "-at_install", "gz_o1e")
class TestO1eTermoInclusaoTitularFalecido(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (O1E termo)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano O1E", "convenio_id": cls.convenio.id, "vigencia_inicio": "2020-01-01",
            "trocas_max": 10, "permanencia_meses": 12, "trocas_periodo_meses": 12,
            "dependentes_max": 5})
        cls.gestor = new_test_user(
            cls.env, login="gestor_o1e_termo", groups="base.group_user,gz_clinica.group_gestor",
            company_id=cls.env.company.id, company_ids=[cls.env.company.id])

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular O1E Termo", vat=CPF_TIT, email="t@o1e.test")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-O1ET"})
        self.Contrato._cron_gz_termos_enviar()
        adesao = self.Contrato.search([("vinculo_id", "=", self.v_tit.id)], limit=1)
        adesao.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")
        self.filha = self._gz_paciente("Filha O1E Termo", vat=CPF_DEP)
        self.v_dep = self.Vinculo.create({
            "paciente_id": self.filha.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-O1ET"})
        self.termo = self.Contrato.search([("dependente_vinculo_ids", "in", self.v_dep.ids),
                                           ("efeito", "=", "inclusao")], limit=1)
        self.assertTrue(self.termo, "cenário: o termo de inclusão nasceu")
        self.Contrato._cron_gz_termos_enviar()
        self.assertEqual(self.termo.estado, "em_assinatura", self.termo.envio_erro)

    def _assinar(self):
        self.termo.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")
        self.assertEqual(self.termo.estado, "assinado")

    def _informar(self):
        self.titular._gz_registrar_falecimento(
            self.env.company._gz_hoje() - timedelta(days=1), self.gestor, self.env.company)

    def test_controle_titular_vivo_executa(self):
        self._assinar()
        self.assertEqual(self.termo.efeito_estado, "executado", self.termo.efeito_mensagem)

    def test_titular_com_falecimento_informado_efeito_falha_com_a_frase(self):
        self._informar()
        self._assinar()
        self.assertEqual(self.termo.efeito_estado, "falhou")
        self.assertIn("Transferir titularidade", self.termo.efeito_mensagem)
        self.assertIn("Titular O1E Termo", self.termo.efeito_mensagem)
        atividade = self.termo.activity_ids.filtered(
            lambda a: a.summary == "Contrato assinado: efeito pendente")
        self.assertTrue(atividade, "a atividade ao responsável")
        self.assertIn("Transferir titularidade", atividade[0].note)
        self.assertTrue(self.v_dep.ativo, "ninguém foi ativado nem desligado pelo efeito")

    def test_titular_com_falecimento_confirmado_efeito_falha(self):
        self._informar()
        self.titular._gz_confirmar_falecimento(self.gestor)
        self._assinar()
        self.assertEqual(self.termo.efeito_estado, "falhou")
        self.assertIn("Transferir titularidade", self.termo.efeito_mensagem)

    def test_nao_e_falecimento_e_reexecutar_executa(self):
        """O gestor vê que era engano, "Não é falecimento", e reexecuta o efeito: executado."""
        self._informar()
        self._assinar()
        self.assertEqual(self.termo.efeito_estado, "falhou")
        self.titular._gz_falecimento_nao_confirmado(self.gestor)
        self.termo.sudo().action_reexecutar_efeito()
        self.assertEqual(self.termo.efeito_estado, "executado", self.termo.efeito_mensagem)
