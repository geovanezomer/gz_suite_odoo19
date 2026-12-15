# -*- coding: utf-8 -*-
"""FR14 (26/10/2026, dono: "só não gere multas duplas"): o contrato já cancelado não se cancela de
novo — a segunda chamada de `gz_cancelar_contrato` (a recepção pela Gestão de Contratos e depois o
gestor no Odoo; o assistente aberto duas vezes) é recusada e NÃO fatura a multa outra vez.

Contra o código antigo: a segunda chamada passava, e a multa fixa entrava em dobro no histórico.

Rodar: --test-tags gz_up_fr14
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_up_fr14")
class TestFr14MultaDupla(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (FR14)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses (FR14)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "fixa", "multa_valor_fixo": 150.0})

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular FR14")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-FR14",
            "data_adesao": self.hoje - relativedelta(months=3)})
        self.v_tit.gz_registrar_aceite("presencial", "termo de teste")

    def _multas(self):
        return self.v_tit.evento_ids.filtered(lambda e: e.tipo == "multa")

    def test_segundo_cancelamento_recusado_sem_segunda_multa(self):
        self.assertEqual(self.v_tit.gz_cancelar_contrato("Mudou de cidade"), 150.0)
        self.assertFalse(self.v_tit.ativo)
        self.assertEqual(len(self._multas()), 1)
        with self.assertRaisesRegex(UserError, "já está cancelado"):
            self.v_tit.gz_cancelar_contrato("De novo")
        self.assertEqual(len(self._multas()), 1, "A multa não pode entrar duas vezes")

    def test_isento_tambem_nao_cancela_de_novo(self):
        self.v_tit.gz_cancelar_contrato("Desistência", isentar_multa=True)
        self.assertFalse(self._multas())
        with self.assertRaisesRegex(UserError, "já está cancelado"):
            self.v_tit.gz_cancelar_contrato("De novo")
        self.assertFalse(self._multas())
