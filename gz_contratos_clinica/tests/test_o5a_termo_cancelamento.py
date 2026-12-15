# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 5, O5A — "Desfazer cancelamento" na ponte dos termos.

O cancelamento gera o termo de cancelamento para a família assinar. Desfeito o cancelamento
(engano), o termo AINDA NÃO ASSINADO perde o sentido e é cancelado com a nota (nada se apaga); a
janela avisa antes.

Vermelho contra o `o2_integra` (8360428): não há "Desfazer cancelamento". Rodar: --test-tags gz_o5a
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_termos import _ligar_termos


@tagged("post_install", "-at_install", "gz_o5a", "gz_o5a_termos")
class TestO5aTermoDoCancelamento(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa O5A (termos)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano O5A termos", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10, "permanencia_meses": 0,
            "trocas_periodo_meses": 12, "dependentes_max": 5})
        cls.admin = new_test_user(
            cls.env, login="o5a_termos_admin",
            groups="base.group_user,base.group_system,gz_clinica.group_gestor")

    def test_termo_de_cancelamento_nao_assinado_e_encerrado(self):
        titular = self._gz_paciente("Titular O5A Termos", vat="390.533.447-05",
                                    email="t@o5a.test")
        v_tit = self.Vinculo.create({
            "paciente_id": titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-O5A-TERMOS",
            "data_adesao": fields.Date.context_today(titular) - relativedelta(days=60)})
        self.Contrato._cron_gz_termos_enviar()
        adesao = self.Contrato.search([("vinculo_id", "=", v_tit.id)], limit=1)
        adesao.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        termo = self.Contrato.search([
            ("vinculo_id", "=", v_tit.id),
            ("tipo_id", "=", self.env.ref("gz_contratos_clinica.tipo_termo_cancelamento").id)])
        self.assertEqual(len(termo), 1, "o cenário: o termo de cancelamento nasceu")
        self.assertNotIn(termo.estado, ("assinado", "cancelado"))
        previa = v_tit.with_user(self.admin).gz_previa_desfazer_cancelamento()
        self.assertIn(termo.name, " ".join(previa["linhas"]))
        v_tit.with_user(self.admin).gz_desfazer_cancelamento("Titular errado")
        self.assertTrue(v_tit.ativo)
        self.assertEqual(termo.estado, "cancelado", "o termo sem assinatura perde o sentido")
        self.assertIn("Titular errado", " ".join(termo.message_ids.mapped("body")))
        self.assertEqual(adesao.estado, "assinado", "nada se apaga: a adesão assinada fica")
        self.assertFalse(self.Contrato.search([
            ("vinculo_id", "=", v_tit.id), ("estado", "!=", "cancelado"),
            ("id", "not in", adesao.ids)]), "voltar não gera termo de adesão novo")
