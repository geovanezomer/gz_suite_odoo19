# -*- coding: utf-8 -*-
"""FR3 (22/10/2026; D-R4 e A4 da Gestão de Contratos): o TERMO ADITIVO de dados.

O aditivo nasce do titular ativo com o que muda (antes → depois), cita o contrato que retifica, sai
para assinatura como os outros termos e, ASSINADO, aplica os dados pelo `gz_clinica` — plano,
permanência, multa e o aceite (a prova da adesão) ficam como estavam. O conteúdo do aditivo é do
servidor; o aditivo não entra na junção dos termos da família.

Vermelhos (na tag `r2` o tipo, o modelo e os campos não existem): todos, menos
`test_rpc_nao_cria_aditivo` (guarda).
"""
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_termos import _ligar_termos


@tagged("post_install", "-at_install", "gz_up_fr3")
class TestFR3AditivoTermo(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (aditivo)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano aditivo", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10, "permanencia_meses": 12,
            "trocas_periodo_meses": 12, "dependentes_max": 5})
        cls.recepcao = new_test_user(cls.env, login="fr3_recepcao_termo",
                                     groups="base.group_user,gz_clinica.group_recepcao")

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular Aditivo", vat="529.982.247-25",
                                         email="t@aditivo.test", street="Rua Velha, 10")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-ADIT"})
        self.Contrato._cron_gz_termos_enviar()
        self.adesao = self.Contrato.search([("vinculo_id", "=", self.v_tit.id)], limit=1)
        self.adesao.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")
        self.assertEqual(self.v_tit.aceite_estado, "aceito")

    def _resumo(self):
        return [{"quem": "Titular", "rotulo": "Endereço", "antes": "Rua Velha, 10",
                 "depois": "Rua Nova, 120"}]

    def _aditivo(self):
        return self.v_tit._gz_termo_aditivo(
            {"titular": {"street": "Rua Nova, 120"}, "rotulos": ["titular: endereço"]},
            self._resumo(), original=self.adesao)

    def test_aditivo_nasce_sai_e_ao_assinar_aplica_os_dados(self):
        aceite = (self.v_tit.aceite_evidencia, self.v_tit.aceite_em)
        aditivo = self._aditivo()
        self.assertEqual(aditivo.tipo_id, self.env.ref("gz_contratos_clinica.tipo_termo_aditivo"))
        self.assertEqual(aditivo.efeito, "aditivo")
        self.assertTrue(aditivo.name.startswith("TADIT"))
        self.assertTrue(aditivo.envio_pendente)
        self.assertEqual(aditivo.gz_aditivo_original_id, self.adesao)
        self.Contrato._cron_gz_termos_enviar()
        self.assertEqual(aditivo.estado, "em_assinatura", aditivo.envio_erro)
        texto = str(aditivo.corpo_renderizado) + str(aditivo.anexos_renderizados)
        for esperado in ("Termo aditivo ao contrato de adesão", self.adesao.name,
                         "Demais condições mantidas", "Anexo I — O que muda", "Rua Velha, 10",
                         "Rua Nova, 120", "2.200-2"):
            self.assertIn(esperado, texto)
        self.assertEqual(self.titular.street, "Rua Velha, 10", "o contrato atual vale até assinar")
        aditivo.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")
        self.assertEqual(aditivo.estado, "assinado")
        self.assertEqual(aditivo.efeito_estado, "executado", aditivo.efeito_mensagem)
        self.assertEqual(self.titular.street, "Rua Nova, 120")
        self.v_tit.invalidate_recordset()
        self.assertEqual((self.v_tit.aceite_evidencia, self.v_tit.aceite_em), aceite,
                         "o aceite (a prova da adesão) é o do contrato original")
        self.assertEqual(self.v_tit.gz_termo_contrato_id, self.adesao,
                         "o termo do vínculo continua sendo a adesão")

    def test_conteudo_do_aditivo_so_pelo_servidor(self):
        aditivo = self._aditivo()
        for vals in ({"gz_aditivo_dados": {"titular": {"name": "Forjado"}}},
                     {"gz_aditivo_resumo": []}, {"gz_aditivo_original_id": False}):
            with self.assertRaisesRegex(UserError, "só pelo sistema"):
                aditivo.with_user(self.recepcao).write(vals)
        with self.assertRaisesRegex(UserError, "só pelo sistema"):
            self.Contrato.with_user(self.recepcao).create({
                "tipo_id": aditivo.tipo_id.id, "gz_aditivo_dados": {"x": 1}})

    def test_aditivo_fora_da_juncao_e_so_titular_ativo(self):
        aditivo = self._aditivo()
        dep = self.Vinculo.create({
            "paciente_id": self._gz_paciente("Dependente Junção").id,
            "convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
            "titular_id": self.titular.id, "numero_identificacao": "UC-ADIT"})
        self.assertFalse(aditivo.dependente_vinculo_ids, "a inclusão não entra no aditivo")
        self.assertTrue(self.Contrato.search([
            ("dependente_vinculo_ids", "in", dep.ids),
            ("tipo_id", "=", self.env.ref("gz_contratos_clinica.tipo_termo_inclusao").id)]))
        with self.assertRaisesRegex(UserError, "titular ativo"):
            dep._gz_termo_aditivo({"titular": {}}, self._resumo())
        with self.assertRaisesRegex(UserError, "não tem o que mudar"):
            self.v_tit._gz_termo_aditivo({"titular": {"name": "X"}}, [])

    def test_rpc_nao_cria_aditivo(self):
        """Guarda: método privado (o `call_kw` recusa) — e ele existe (o Python chama)."""
        from odoo.service.model import call_kw
        self.assertTrue(hasattr(self.Vinculo, "_gz_termo_aditivo"))
        with self.assertRaises(AccessError):
            call_kw(self.Vinculo.with_user(self.recepcao), "_gz_termo_aditivo",
                    [self.v_tit.ids, {}, self._resumo()], {})
