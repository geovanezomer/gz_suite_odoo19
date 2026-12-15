# -*- coding: utf-8 -*-
"""Correção 1 da obra 0512 — os canais com a mesma regra (dono, 05/12 16:55).

* Q59 (D4): o "Aprovar" do backend exige o termo assinado, como o balcão — a regra é da aprovação
  (`action_aprovar` → `_gz_exigir_termo_assinado`), que os dois chamam. Vermelho no código antigo:
  o backend aprovava o pedido sem termo nenhum.
* Q58 (D5/CAN-2): aprovar a solicitação de convênio do portal NÃO cria titular ativo; o paciente
  recebe o caminho da adesão pelo site (o mesmo fluxo: dados, termo, aprovação). Vermelho no código
  antigo: o vínculo de titular nascia ativo.

Rodar: --test-tags gz_0512_corr1
"""
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

from .test_conferencia import _Cenario, _cpf


@tagged("post_install", "-at_install", "gz_0512_corr1")
class TestCanaisComAMesmaRegra(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()

    def test_q59_backend_nao_aprova_sem_termo_assinado(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Corr1 Lima"],
                              termo=None)
        self.assertFalse(pedido._gz_termos(), "cenário: nenhum termo")
        with self.assertRaisesRegex(UserError, "não tem termo assinado"):
            pedido.with_user(self.sec_a).action_aprovar()
        self.assertFalse(pedido.vinculo_ids.ativo)
        # com o termo assinado, aprova (guarda)
        com_termo = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Bia Corr1 Lima"],
                                 termo="assinado")
        com_termo.with_user(self.sec_a).action_aprovar()
        self.assertEqual(com_termo.estado, "concluida")

    def test_q58_solicitacao_de_convenio_nao_cria_titular_ativo(self):
        pessoa = self.env["res.partner"].create({
            "name": "Rui Portal Corr1", "is_paciente": True, "vat": _cpf("712349981"),
            "data_nascimento": NASCIMENTO_ADULTO})
        solicitacao = self.env["gz.clinica.solicitacao.cadastro"].sudo().create({
            "paciente_id": pessoa.id, "solicitante_id": pessoa.id, "tipo": "convenio",
            "convenio_id": self.coop_a.id, "numero_identificacao": "UC-PORTAL-CORR1",
            "company_id": self.emp_a.id})
        solicitacao.with_user(self.recep_a).action_aprovar()
        self.assertFalse(self.env["gz.clinica.paciente.convenio"].sudo().search_count([
            ("paciente_id", "=", pessoa.id)]), "nenhum vínculo nasce pelo portal")
        recado = solicitacao.message_ids.filtered(lambda m: "/adesao/coop-conferencia-a" in (
            m.body or ""))
        self.assertTrue(recado, "o caminho da adesão pelo site")
        self.assertIn(pessoa, recado.partner_ids)
