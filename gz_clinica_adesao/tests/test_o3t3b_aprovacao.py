# -*- coding: utf-8 -*-
"""Obra 2011, onda 3, 3c (O3T3B): com o parâmetro `gz_clinica.identidade_exige_termo` LIGADO, a
aprovação do pedido (pré-cadastro e inclusão) continua passando — o vínculo em aprovação não tem
contrato ativo com histórico, e a aprovação só PREENCHE o que falta no cadastro existente
(`cadastro.py`, `_gz_ativar_titular`). Pelo caminho real (`action_aprovar` da secretária).
Rodar: --test-tags gz_o3t3b
"""
from odoo import fields
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, marca_do_servidor

from ..models.adesao import so_digitos
from .test_conferencia import PNG, _Cenario
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from .fabrica import simular_termo_assinado
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

PARAM = "gz_clinica.identidade_exige_termo"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_o3t3b")
class TestO3T3BAprovacaoNaoBarrada(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(PARAM, True)
        self._simular_whatsapp()

    def test_aprovacao_da_adesao_nao_e_barrada(self):
        # pré-cadastro de quem JÁ é paciente (sem nascimento nem endereço no cadastro): a aprovação
        # preenche o que falta
        cpf = _cpf("719700011")
        existente = self.env["res.partner"].create({
            "name": "Rita O3T3B Dias", "is_paciente": True, "vat": cpf,
            "phone": "+55 48 98811-0011"})
        # o pré-cadastro nasce aguardando pela válvula de sistema (como o autoatendimento); a
        # regra de adulto (Q47) vale na aprovação, que preenche o nascimento do pedido
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().with_context(
            gz_transferencia=marca_do_servidor()).create({
            "paciente_id": existente.id, "convenio_id": self.coop_a.id,
            "tipo_titularidade": "titular", "numero_identificacao": "UC-O3T3B-01",
            "ativo": False, "aguardando_aprovacao": True})
        cadastro = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "titular_id": existente.id, "titular_vinculo_id": vinculo.id,
            "titular_criado": False, "convenio_id": self.coop_a.id,
            "company_id": self.emp_a.id, "cpf": so_digitos(cpf),
            "celular": so_digitos(existente.phone)[-11:], "t_nome": existente.name,
            "t_nascimento": "1985-04-03", "t_cidade": "Criciúma",
            "foto_conta": PNG, "foto_documento": PNG, "foto_selfie": PNG,
            "estado": "pendente", "enviada_em": fields.Datetime.now()})
        simular_termo_assinado(cadastro)   # Q59: aprova com o termo assinado
        cadastro.with_user(self.sec_a).action_aprovar()
        self.assertEqual(cadastro.estado, "concluida")
        self.assertTrue(vinculo.ativo)
        self.assertEqual(str(existente.data_nascimento), "1985-04-03")
        self.assertEqual(existente.city, "Criciúma")
        # inclusão: os dependentes entram
        titular = self.env["res.partner"].create({
            "name": "Marina O3T3B Lima", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("719700012"),
            "phone": "+55 48 98811-0012"})
        v_tit = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": self.coop_a.id,
            "numero_identificacao": "UC-O3T3B-02"})
        pedido = self._pedido(titular, v_tit, self.emp_a, ["Ana O3T3B Lima"])
        pedido.with_user(self.sec_a).action_aprovar()
        self.assertEqual(pedido.estado, "concluida")
        self.assertTrue(pedido.vinculo_ids.ativo)
