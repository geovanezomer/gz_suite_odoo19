# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 2, O2A — C7/BUG-04: cancelar o titular encerra o ADITIVO (e a
inclusão) ainda por assinar da família.

Antes, o cancelamento cancelava só os termos de adesão e de inclusão do titular: o aditivo em
assinatura ficava vivo, e assinado depois (ou numa readesão) aplicava dados num contrato que já não
existia. Agora fica "Cancelado", com a nota "Encerrado: contrato cancelado" — nada se apaga.

Vermelho contra o main 64d70ca: o aditivo continuava "em assinatura". Rodar: --test-tags gz_o2a
"""
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_termos import _ligar_termos


@tagged("post_install", "-at_install", "gz_o2a", "gz_o2a_termos")
class TestO2aTermosAbertos(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa O2A (termos)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano O2A termos", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10, "permanencia_meses": 12,
            "trocas_periodo_meses": 12, "dependentes_max": 5})

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular O2A Termos", vat="390.533.447-05",
                                         email="t@o2a.test", street="Rua Velha, 10")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-O2A-TERMOS"})
        self.Contrato._cron_gz_termos_enviar()
        self.adesao = self.Contrato.search([("vinculo_id", "=", self.v_tit.id)], limit=1)
        self.adesao.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")

    def test_aditivo_em_assinatura_e_encerrado(self):
        aditivo = self.v_tit._gz_termo_aditivo(
            {"titular": {"street": "Rua Nova, 120"}, "rotulos": ["titular: endereço"]},
            [{"quem": "Titular", "rotulo": "Endereço", "antes": "Rua Velha, 10",
              "depois": "Rua Nova, 120"}], original=self.adesao)
        self.Contrato._cron_gz_termos_enviar()
        self.assertEqual(aditivo.estado, "em_assinatura", aditivo.envio_erro)
        previa = self.v_tit.gz_previa_cancelamento()
        self.assertTrue(any(aditivo.name in frase for frase in previa["abertos"]))
        self.assertIn("pedidos abertos encerrados: 1", previa["texto"])
        self.v_tit.gz_cancelar_contrato("Mudou de cidade")
        self.assertEqual(aditivo.estado, "cancelado", "o aditivo aberto é encerrado")
        self.assertIn("contrato cancelado", " ".join(aditivo.message_ids.mapped("body")))
        self.assertEqual(self.adesao.estado, "assinado", "nada se apaga: o assinado fica")
        self.assertEqual(self.titular.street, "Rua Velha, 10", "o aditivo não vale mais")
