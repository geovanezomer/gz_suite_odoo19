# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 2, O2A — C7/BUG-04/ODO-9: cancelar o titular ENCERRA o
pedido aberto da família (site e balcão) com o motivo "contrato cancelado".

Antes, o pedido ficava "pendente": a aprovação recusava depois com a mensagem técnica da família, e
o pedido velho travava o "Contrato novo" do mesmo CPF (`_gz_em_curso`). Agora o pedido termina
"Cancelado", os pendentes são soltos e o termo não assinado é cancelado — nada se apaga.

Vermelho contra o main 64d70ca: o pedido continuava aberto. Rodar: --test-tags gz_o2a
"""
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_conferencia import _Cenario
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_o2a", "gz_o2a_pedido")
class TestO2aPedidoEncerradoNoCancelamento(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()
        cls._o2a = 0

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def _titular_novo(self):
        type(self)._o2a += 1
        n = self._o2a
        titular = self.env["res.partner"].create({
            "name": "Marina O2A %02d Lima" % n, "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO,
            "vat": _cpf("7277%05d" % n), "phone": "+55 48 9%04d-%04d" % (8600 + n, n)})
        vinculo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": self.coop_a.id,
            "numero_identificacao": "UC-O2A-%02d" % n})
        return titular, vinculo

    def test_pedido_pendente_com_termo_assinado_e_encerrado(self):
        titular, vinculo = self._titular_novo()
        pedido = self._pedido(titular, vinculo, self.emp_a, ["Ana O2A %02d Lima" % self._o2a],
                              termo="assinado")
        dep = pedido.vinculo_ids
        self.assertTrue(dep.aguardando_aprovacao)
        previa = vinculo.gz_previa_cancelamento()
        self.assertTrue(any(pedido.name in frase for frase in previa["abertos"]),
                        "o S2 lista o pedido aberto")
        vinculo.gz_cancelar_contrato("Mudou de cidade")
        self.assertEqual(pedido.estado, "cancelada", "o pedido aberto é encerrado")
        self.assertIn("contrato cancelado", pedido.motivo_pendencia or "")
        self.assertFalse(dep.aguardando_aprovacao, "quem aguardava é solto")
        self.assertEqual(pedido.termo_ids.estado, "assinado", "nada se apaga: o termo assinado fica")
        with self.assertRaises(UserError):
            pedido.with_user(self.sec_a).action_aprovar()
        self.assertFalse(dep.ativo)
        Adesao = self.env["gz.clinica.adesao"]
        self.assertFalse(Adesao._gz_em_curso(cpf=titular.vat),
                         "o pedido velho não trava o 'Contrato novo' do mesmo CPF")

    def test_pedido_com_termo_em_assinatura_cancela_o_termo(self):
        titular, vinculo = self._titular_novo()
        pedido = self._pedido(titular, vinculo, self.emp_a, ["Bia O2A %02d Lima" % self._o2a],
                              termo="em_assinatura", estado="aguardando_assinatura")
        termo = pedido.termo_ids
        self.assertNotIn(termo.estado, ("assinado", "cancelado"), "o cenário: termo aberto")
        vinculo.sudo().write({"ativo": False})      # a remessa / o RPC: o mesmo efeito
        self.assertEqual(pedido.estado, "cancelada")
        self.assertEqual(termo.estado, "cancelado")
