# -*- coding: utf-8 -*-
"""FR3 (22/10/2026; D-R4 e A4 da Gestão de Contratos): o efeito do TERMO ADITIVO no vínculo.

O aditivo assinado muda SÓ os dados da lista fechada do titular ativo e dos dependentes ativos da
família dele; plano, data de adesão, permanência, multa e aceite não mudam; o histórico do
contrato ganha o evento "Aditivo ao contrato" e a ficha do titular, a nota. Por RPC, nada.

Vermelhos (falham na tag `r2`: o método e o tipo de evento não existem): todos menos
`test_rpc_nao_aplica_aditivo` (guarda: o método nem existia, a RPC já falhava).
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_up_fr3")
class TestFR3Aditivo(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Aditivo (fr3)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses (fr3)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional", "multa_percentual": 100.0,
            "trocas_max": 20, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(cls.env, login="fr3_recepcao_aditivo",
                                     groups="base.group_user,gz_clinica.group_recepcao")

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Marina Aditivo Lima", phone="48999990000",
                                         street="Rua Velha, 10", city="Criciúma")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-FR3-1",
            "data_adesao": self.hoje - relativedelta(months=3)})
        self.v_tit.gz_registrar_aceite("presencial", "termo de teste FR3")
        filha = self._gz_paciente("Lia Aditivo Lima", data_nascimento="2016-05-10")
        self.v_dep = self.Vinculo.create({
            "paciente_id": filha.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-FR3-1"})

    def _dados(self):
        return {"titular": {"name": "Marina Aditivo Lima Souza", "street": "Rua Nova, 120",
                            "city": "Forquilhinha"},
                "dependentes": {str(self.v_dep.id): {"data_nascimento": "2016-06-10"}},
                "rotulos": ["titular: nome", "titular: endereço", "Lia: nascimento"]}

    def test_aplica_so_os_dados_e_registra_o_evento(self):
        antes = (self.v_tit.data_adesao, self.v_tit.plano_id, self.v_tit.gz_permanencia_ate,
                 self.v_tit.aceite_estado, self.v_tit.aceite_evidencia)
        multa = self.v_tit.gz_calcular_multa()
        self.assertTrue(self.v_tit.gz_aplicar_aditivo(self._dados(), evidencia="TADIT/0001"))
        self.assertEqual(self.titular.name, "Marina Aditivo Lima Souza")
        self.assertEqual(self.titular.street, "Rua Nova, 120")
        self.assertEqual(self.titular.city, "Forquilhinha")
        self.assertEqual(self.titular.phone, "48999990000", "o celular não é do aditivo")
        self.assertEqual(str(self.v_dep.paciente_id.data_nascimento), "2016-06-10")
        self.v_tit.invalidate_recordset()
        self.assertEqual((self.v_tit.data_adesao, self.v_tit.plano_id,
                          self.v_tit.gz_permanencia_ate, self.v_tit.aceite_estado,
                          self.v_tit.aceite_evidencia), antes,
                         "A4: adesão, plano, permanência e aceite não mudam")
        self.assertEqual(self.v_tit.gz_calcular_multa(), multa, "a multa não muda")
        evento = self.env["gz.clinica.vinculo.evento"].search(
            [("vinculo_id", "=", self.v_tit.id), ("tipo", "=", "aditivo")])
        self.assertEqual(len(evento), 1)
        self.assertIn("TADIT/0001", evento.motivo)
        self.assertIn("titular: nome", evento.motivo)
        self.assertNotIn("Souza", evento.motivo, "o evento leva os rótulos, não os valores")
        notas = " ".join(self.titular.message_ids.mapped(lambda m: m.body or ""))
        self.assertIn("Aditivo ao contrato", notas)

    def test_lista_fechada_de_campos(self):
        for proibido in ({"titular": {"phone": "48911112222"}}, {"titular": {"vat": "000"}},
                         {"titular": {"is_company": True}},
                         {"dependentes": {str(self.v_dep.id): {"phone": "1"}}}):
            with self.assertRaisesRegex(UserError, "não muda o campo"):
                self.v_tit.gz_aplicar_aditivo(proibido)

    def test_dependente_de_outra_familia_ou_inativo_recusado(self):
        outro = self._gz_paciente("Outro Titular Aditivo")
        Vinculo = self.Vinculo
        v_outro = Vinculo.create({"paciente_id": outro.id, "convenio_id": self.convenio.id,
                                  "numero_identificacao": "UC-FR3-2"})
        alheio = Vinculo.create({
            "paciente_id": self._gz_paciente("Dependente Alheio").id,
            "convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
            "titular_id": outro.id, "numero_identificacao": "UC-FR3-2"})
        with self.assertRaisesRegex(UserError, "não está ativo nesta família"):
            self.v_tit.gz_aplicar_aditivo({"dependentes": {str(alheio.id): {"name": "X Y"}}})
        with self.assertRaisesRegex(UserError, "titular ativo"):
            self.v_dep.gz_aplicar_aditivo({"titular": {"name": "X Y"}})
        v_outro.ativo = False
        with self.assertRaisesRegex(UserError, "titular ativo"):
            v_outro.gz_aplicar_aditivo({"titular": {"name": "X Y"}})
        with self.assertRaisesRegex(UserError, "não muda nada"):
            self.v_tit.gz_aplicar_aditivo({"titular": {}})

    def test_rpc_nao_aplica_aditivo(self):
        """Guarda: o método é privado (o `call_kw` recusa) — a recepção não aplica dado sem o termo
        assinado."""
        from odoo.service.model import call_kw
        with self.assertRaises(AccessError):
            call_kw(self.Vinculo.with_user(self.recepcao), "gz_aplicar_aditivo",
                    [self.v_tit.ids, self._dados()], {})
        self.assertEqual(self.titular.name, "Marina Aditivo Lima")
