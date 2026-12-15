# -*- coding: utf-8 -*-
"""Onda 1, tarefa A (P1, ENG-1): o "Aprovar" do pré-cadastro do SITE no Odoo passa pela regra "um
titular por UC" do núcleo (`gz_clinica/models/vinculo_uc_titular.py`). Até o main 959b622 só a área
da recepção conferia a UC; aprovar pelo Odoo ativava o segundo titular da mesma conta de luz.

D11 do dono (24/11/2026): no MESMO convênio, recusa (frase neutra); em OUTRO convênio, aprova e
deixa o alerta na ficha.

Vermelho contra o main: `test_aprovar_no_odoo_com_uc_ocupada_no_mesmo_convenio_recusa`.
Rodar: --test-tags gz_o1a
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, marca_do_servidor
from ..models.adesao import so_digitos
from .test_conferencia import PNG, _Cenario
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from .fabrica import simular_termo_assinado
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

UC = "321.000-9"


@tagged("post_install", "-at_install", "gz_o1a")
class TestO1aAprovarCadastroUc(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()
        (cls.coop_a | cls.coop_b).write({"is_cooperativa": True})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        dona = cls.env["res.partner"].create({
            "name": "Moradora Anterior O1a", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("819230001")})
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": dona.id, "convenio_id": cls.coop_a.id, "numero_identificacao": UC,
            "data_adesao": cls.hoje - relativedelta(months=6)})

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def _pre_cadastro(self, convenio, empresa, uc, base):
        """O pré-cadastro como o envio do site deixa: o paciente, o vínculo de titular INATIVO
        aguardando a aprovação (caminho de sistema) e o pedido pendente, com as fotos."""
        titular = self.env["res.partner"].create({
            "name": "Inquilino Novo %s" % base, "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf(base),
            "phone": "+55 48 99%s-%s" % (base[:3], base[3:7])})
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().with_context(
            gz_transferencia=marca_do_servidor()).create({
                "paciente_id": titular.id, "convenio_id": convenio.id,
                "tipo_titularidade": "titular", "numero_identificacao": uc, "ativo": False})
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET aguardando_aprovacao = TRUE "
                            "WHERE id = %s", (vinculo.id,))
        vinculo.invalidate_recordset()
        pedido = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "titular_id": titular.id, "titular_vinculo_id": vinculo.id,
            "convenio_id": convenio.id, "company_id": empresa.id,
            "cpf": so_digitos(titular.vat), "celular": so_digitos(titular.phone)[-11:],
            "t_nome": titular.name, "t_uc": uc, "tipo_documento": "cnh",
            "foto_conta": PNG, "foto_documento": PNG, "foto_selfie": PNG,
            "estado": "pendente", "enviada_em": fields.Datetime.now()})
        simular_termo_assinado(pedido)   # Q59: aprova com o termo assinado
        return pedido, vinculo

    def test_aprovar_no_odoo_com_uc_ocupada_no_mesmo_convenio_recusa(self):
        pedido, vinculo = self._pre_cadastro(self.coop_a, self.emp_a, "0321.000-9", "819230002")
        with self.assertRaises(UserError) as erro:
            pedido.action_aprovar()
        self.assertIn("Esta UC já tem um titular ativo neste convênio", str(erro.exception))
        self.assertNotIn("Moradora Anterior", str(erro.exception), "não diz de quem é a UC")
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo)

    def test_aprovar_em_outro_convenio_passa_com_alerta(self):
        pedido, vinculo = self._pre_cadastro(self.coop_b, self.emp_b, UC, "819230003")
        pedido.action_aprovar()
        vinculo.invalidate_recordset()
        self.assertTrue(vinculo.ativo, "D11: outra cooperativa não recusa")
        self.assertTrue(vinculo.gz_uc_alerta)
        notas = " ".join(vinculo.paciente_id.message_ids.mapped(lambda m: m.body or ""))
        self.assertIn("outro convênio", notas)
        self.assertNotIn("Moradora Anterior", notas)
