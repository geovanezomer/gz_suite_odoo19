# -*- coding: utf-8 -*-
"""O5B (onda 5 do ciclo do contrato; D1, cenário 6b): os termos da troca para OUTRA cooperativa.

* O titular assinou ANTES o termo de adesão da cooperativa nova (a autorização de débito na UC nova):
  o termo de adesão (`tipo_termo_adesao`, o caminho do O2B) nasce "assinado em papel" no vínculo
  novo, com os dependentes que foram junto — nunca "a assinar" depois.
* Esse termo, assinado HOJE, NÃO reabre os 7 dias da desistência (a janela é a do contrato
  original): cancelar logo depois paga a multa do plano — também pelo caminho do balcão, que conta a
  janela pela assinatura do termo de adesão.
* A cooperativa antiga recebe a prova: o termo de cancelamento automático (o de qualquer
  cancelamento), e o popup diz isso.

Vermelhos no `o2_integra` 8360428 (não havia `gz_trocar_convenio`). Etiqueta `gz_o5b`."""
import base64

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_termos import _ligar_termos

PDF = base64.b64encode(b"%PDF-1.4\n% termo de adesao da cooperativa nova (o5b)\n")


@tagged("post_install", "-at_install", "gz_o5b")
class TestO5bTermos(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        Partner = cls.env["res.partner"]
        cls.coop_a = Partner.create({"name": "Cooperativa A O5B Termo", "is_company": True,
                                     "is_convenio": True, "is_cooperativa": True,
                                     "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.coop_b = Partner.create({"name": "Cooperativa B O5B Termo", "is_company": True,
                                     "is_convenio": True, "is_cooperativa": True,
                                     "valor_mensalidade": 40.0, "valor_dependente": 20.0})
        for coop, multa in ((cls.coop_a, 150.0), (cls.coop_b, 200.0)):
            cls.env["gz.clinica.plano.comercial"].create({
                "name": "Plano %s" % coop.name, "convenio_id": coop.id,
                "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
                "multa_modelo": "fixa", "multa_valor_fixo": multa, "trocas_max": 1,
                "trocas_periodo_meses": 12, "dependentes_max": 5})
        cls.gestor = new_test_user(
            cls.env, login="o5b_termo_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular O5B Termo", vat="529.982.247-25",
                                         email="titular@o5b.test")
        self.filha = self._gz_paciente("Filha O5B Termo", vat="111.444.777-35")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.coop_a.id,
            "numero_identificacao": "7123.456-01",
            "data_adesao": self.hoje - relativedelta(days=90)})
        self.v_tit.gz_registrar_aceite("presencial", "termo de teste o5b (assinado há 90 dias)")
        self.v_filha = self.Vinculo.create({
            "paciente_id": self.filha.id, "convenio_id": self.coop_a.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "7123.456-01"})

    def _tipo(self, evento):
        return self.env.ref("gz_contratos_clinica.tipo_termo_%s" % evento)

    def _trocar(self):
        return self.v_tit.with_user(self.gestor).gz_trocar_convenio(
            self.coop_b, "7999.888-02", termo=PDF, termo_nome="adesao_b.pdf")

    def test_termo_de_adesao_da_nova_ja_assinado_em_papel_com_a_familia(self):
        novo = self._trocar()
        adesao = self.Contrato.search([("tipo_id", "=", self._tipo("adesao").id),
                                       ("vinculo_id", "=", novo.id)])
        self.assertEqual(len(adesao), 1)
        self.assertEqual(adesao.estado, "assinado")
        self.assertEqual(adesao.assinatura_meio, "papel")
        nova_filha = self.Vinculo.search([("paciente_id", "=", self.filha.id),
                                          ("convenio_id", "=", self.coop_b.id),
                                          ("ativo", "=", True)])
        self.assertEqual(adesao.dependente_vinculo_ids, nova_filha)
        self.assertEqual(novo.aceite_estado, "aceito")

    def test_termo_assinado_hoje_nao_reabre_a_desistencia(self):
        novo = self._trocar()
        self.assertFalse(novo._gz_janela_desistencia(self.hoje)["dentro"])
        self.assertEqual(novo.gz_calcular_multa()[0], 200.0)
        self.assertEqual(novo.with_user(self.gestor).gz_cancelar_contrato("Saiu logo depois"),
                         200.0)

    def test_cancelamento_da_antiga_e_o_popup(self):
        previa = self.v_tit.with_user(self.gestor).gz_troca_convenio_previa(
            self.coop_b, "7999.888-03")
        self.assertIn("termo de cancelamento de %s" % self.coop_a.name, previa["texto"])
        self._trocar()
        cancelamento = self.Contrato.search([("tipo_id", "=", self._tipo("cancelamento").id),
                                             ("vinculo_id", "=", self.v_tit.id)])
        self.assertEqual(len(cancelamento), 1)
        self.assertFalse(self.Contrato.search([("tipo_id", "=", self._tipo("exclusao").id),
                                               ("dependente_vinculo_ids", "in",
                                                self.v_filha.ids)]))
