# -*- coding: utf-8 -*-
"""FF3c (19/10/2026, entrega 1910b): a aprovação pela secretária com marcas forjadas faz o de sempre.

Pendência da FF3b ("prováveis, não medidos"): `action_aprovar` confere o acesso ao pedido e roda em
`sudo` (`conferencia.py`, `for rec in self.sudo()`) — e o `sudo` leva junto o contexto de quem
clicou. Com `gz_transferencia` no contexto da RPC, a ativação dos dependentes e a do titular do
cadastro novo chegavam com `su` E com a marca: sem a inclusão no histórico, sem a adesão (início do
contrato, taxa) e sem as regras do plano. Agora a marca de fluxo é a sentinela do servidor
(`gz_clinica/models/gz_marcas.py`): o servidor marca a aprovação com ela (`gz_termos_desligados`, o
termo já assinado; `gz_adesao_nova`, o rótulo da adesão), e o que o cliente manda não vale.

A secretária clica com o contexto que o cliente mandaria (o `call_kw` faz
`records.with_context(context)`, sem `sudo`). Rodar: --test-tags gz_up_ff3c
"""
from odoo import fields
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, marca_do_servidor

from ..models.adesao import so_digitos
from .test_conferencia import PNG, _Cenario
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from .fabrica import simular_termo_assinado
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

#: as marcas de fluxo (e as do núcleo), forjadas pela secretária junto com o "Aprovar"
FORJADAS = ({"gz_transferencia": True}, {"gz_cancelamento_registrado": True},
            {"gz_aceite_interno": True}, {"gz_adesao_nova": True},
            {"gz_arquivar_pelo_vinculo": True}, {"gz_termos_desligados": True},
            {"gz_termo_cascata": True}, {"gz_remessa": True}, {"gz_origem": "remessa"},
            {"install_mode": True}, {"import_file": True})


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff3c")
class TestFF3cAprovacaoComMarcasForjadas(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls._ff3c = 0

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def _numero(self):
        type(self)._ff3c += 1
        return self._ff3c

    def _titular_novo(self):
        """Uma família da unidade A (cada uma com o seu limite de dependentes)."""
        n = self._numero()
        titular = self.env["res.partner"].create({
            "name": "Marina FF3c %02d Lima" % n, "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO,
            "vat": _cpf("7199%05d" % n), "phone": "+55 48 9%04d-%04d" % (8800 + n, n)})
        vinculo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": self.coop_a.id,
            "numero_identificacao": "UC-FF3C-%02d" % n})
        return titular, vinculo

    def _tipos(self, vinculo):
        return self.Evento.search([("vinculo_id", "=", vinculo.id)], order="id").mapped("tipo")

    def test_secretaria_aprova_a_inclusao_com_marca_forjada(self):
        Contrato = self.env["gz.contrato"].sudo()
        for contexto in ({},) + FORJADAS:
            with self.subTest(contexto=contexto):
                titular, vinculo = self._titular_novo()
                pedido = self._pedido(titular, vinculo, self.emp_a,
                                      ["Ana FF3c %02d Lima" % self._ff3c])
                dep = pedido.vinculo_ids
                termos = Contrato.search_count([("dependente_vinculo_ids", "in", dep.ids)])
                pedido.with_user(self.sec_a).with_context(**contexto).action_aprovar()
                self.assertEqual(pedido.estado, "concluida")
                self.assertTrue(dep.ativo, "o dependente entra na família")
                self.assertFalse(dep.aguardando_aprovacao)
                self.assertEqual(self._tipos(dep), ["inclusao"],
                                 "a entrada passa pelas regras do plano e fica no histórico")
                # Guarda: a marca do SERVIDOR continua valendo — o termo já foi assinado, a
                # aprovação não gera outro.
                self.assertEqual(Contrato.search_count([("dependente_vinculo_ids", "in", dep.ids)]),
                                 termos)

    def test_secretaria_aprova_o_cadastro_novo_com_marca_forjada(self):
        hoje = fields.Date.context_today(self.env["res.partner"])
        for contexto in ({},) + FORJADAS:
            with self.subTest(contexto=contexto):
                n = self._numero()
                cpf = _cpf("7198%05d" % n)
                novo = self.env["res.partner"].with_context(
                    gz_adesao_cadastro_pendente=marca_do_servidor()).create({
                    "name": "Carlos FF3c %02d Dias" % n, "is_paciente": False,
                    "gz_cadastro_pendente": True, "vat": cpf,
                    # obra 0512 (Q47): só adulto vira titular (o pedido do site exige 18 anos)
                    "data_nascimento": NASCIMENTO_ADULTO,
                    "phone": "+55 48 9%04d-%04d" % (7700 + n, n)})
                # O pré-cadastro como o sistema o deixa: inativo, aguardando a aprovação.
                vinculo = self.env["gz.clinica.paciente.convenio"].sudo().create({
                    "paciente_id": novo.id, "convenio_id": self.coop_a.id,
                    "tipo_titularidade": "titular", "numero_identificacao": "UC-FF3C-N%02d" % n,
                    "ativo": False, "aguardando_aprovacao": True})
                adesoes = self._tipos(vinculo).count("adesao")
                cadastro = self.env["gz.clinica.adesao"].sudo().create({
                    "tipo": "cadastro", "titular_id": novo.id, "titular_vinculo_id": vinculo.id,
                    "titular_criado": True, "convenio_id": self.coop_a.id,
                    "company_id": self.emp_a.id, "cpf": so_digitos(cpf),
                    "celular": so_digitos(novo.phone)[-11:], "t_nome": novo.name,
                    "t_nascimento": NASCIMENTO_ADULTO,
                    "foto_conta": PNG, "foto_documento": PNG, "foto_selfie": PNG,
                    "estado": "pendente", "enviada_em": fields.Datetime.now()})
                simular_termo_assinado(cadastro)   # Q59: aprova com o termo assinado
                cadastro.with_user(self.sec_a).with_context(**contexto).action_aprovar()
                self.assertEqual(cadastro.estado, "concluida")
                self.assertTrue(novo.is_paciente)
                self.assertTrue(vinculo.ativo)
                self.assertEqual(self._tipos(vinculo).count("adesao"), adesoes + 1,
                                 "a adesão (contrato novo, taxa) fica no histórico")
                adesao = self.Evento.search([("vinculo_id", "=", vinculo.id),
                                             ("tipo", "=", "adesao")], order="id desc", limit=1)
                self.assertEqual(adesao.motivo, "Adesão pelo autoatendimento",
                                 "o rótulo vem da marca do servidor")
                self.assertEqual(vinculo.sudo().data_inicio_contrato, hoje)
