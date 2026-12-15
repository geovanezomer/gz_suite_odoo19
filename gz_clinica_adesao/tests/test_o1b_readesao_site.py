# -*- coding: utf-8 -*-
"""Onda 1 do ciclo do contrato, tarefa B (24/11/2026): D6 — os caminhos legítimos continuam.

O `gz_clinica` passou a recusar religar pela lista o titular de um contrato que já existiu
(`vinculo_contrato.py`, `write`; `_gz_tem_contrato_anterior`). Aqui, as guardas do lado do site e
do balcão (que chamam o mesmo pedido):

* a READESÃO pelo pedido cria LINHA NOVA (`_gz_cadastrar_titular`) e a aprovação a liga
  (`_gz_ativar_titular`, com `gz_adesao_nova`): a linha antiga (cancelada) não é religada, e o termo
  assinado dela continua lá;
* a família que recomeça (`_gz_reativar_do_encerrado`) continua: o dependente do pedido ENCERRADO
  volta a aguardar e entra na aprovação (vínculo de DEPENDENTE que nunca foi ativado).

Guardas: passam no main 959b622 e continuam passando. Rodar: --test-tags gz_o1b
"""
import base64
from unittest.mock import patch

from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from ..models.adesao import so_digitos
from .test_c1_conferencia import ENVIAR_TERMO, _CenarioTres
from .termo_assinado import simular_termo_assinado

CONTEUDO = b"%PDF-1.4 termo do contrato anterior - o1b site"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_o1b")
class TestO1bReadesaoPeloSite(GzClinicaTestCase, _CenarioTres):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_tres()

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def _anexo_do_campo(self, vinculo):
        return self.env["ir.attachment"].sudo().search([
            ("res_model", "=", vinculo._name), ("res_field", "=", "aceite_documento"),
            ("res_id", "=", vinculo.id)])

    def test_readesao_pelo_pedido_cria_linha_nova_e_a_antiga_fica(self):
        antigo = self.vinc_a
        antigo.with_user(self.recep_a).gz_registrar_aceite(
            "presencial", "Termo impresso e assinado (o1b site)",
            documento=base64.b64encode(CONTEUDO), nome_documento="termo_antigo.pdf")
        antigo.with_user(self.recep_a).gz_cancelar_contrato("Mudou de cidade (o1b site)")
        self.assertFalse(antigo.ativo)
        # o pedido do site (o balcão abre o mesmo) para a titular que já foi associada
        pedido = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "titular_id": self.titular_a.id,
            "convenio_id": antigo.convenio_id.id, "company_id": self.emp_a.id,
            "cpf": so_digitos(self.titular_a.vat),
            "celular": so_digitos(self.titular_a.phone)[-11:],
            "t_nome": self.titular_a.name, "t_uc": antigo.numero_identificacao})
        with patch(ENVIAR_TERMO, return_value=None):
            novo = pedido._gz_cadastrar_titular()
        self.assertTrue(novo)
        self.assertNotEqual(novo, antigo, "a readesão é LINHA NOVA")
        self.assertFalse(novo.ativo)
        pedido._gz_ativar_titular()
        novo.invalidate_recordset()
        antigo.invalidate_recordset()
        self.assertTrue(novo.ativo)
        adesao = novo.evento_ids.filtered(lambda e: e.tipo == "adesao")
        # O2D (C8): quem já teve contrato encerrado neste convênio volta por READESÃO
        self.assertEqual(adesao.mapped("motivo"), ["Readesão"])
        self.assertFalse(antigo.ativo, "a linha antiga não é religada")
        self.assertEqual(antigo.aceite_estado, "aceito")
        self.assertEqual(self._anexo_do_campo(antigo).raw, CONTEUDO,
                         "o termo assinado do contrato anterior continua no vínculo antigo")

    def test_familia_que_recomeca_continua(self):
        """`_gz_reativar_do_encerrado` (S22): o dependente do pedido encerrado volta a aguardar e
        entra na aprovação — é vínculo de dependente que nunca esteve ativo, fora do D6."""
        primeiro = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Gina Recomeço o1b"])
        gina, vinculo = primeiro.dependente_ids.partner_id, primeiro.vinculo_ids
        cpf = so_digitos(primeiro.dependente_ids.cpf)
        self.env["gz.clinica.adesao.recusar"].with_user(self.sec_a).create({
            "adesao_id": primeiro.id, "acao": "cancelar", "avisar": False,
            "motivo": "Trocou de celular, vai refazer pelo site."}).action_recusar()
        self.assertFalse(gina.active)
        self.pedido_a.sudo().estado = "concluida"
        segundo = self._pedido(self.titular_a, self.vinc_a, self.emp_a, estado="identificada")
        with patch(ENVIAR_TERMO, return_value=None):
            segundo._gz_incluir([{
                "nome": "Gina Recomeço o1b", "cpf": cpf, "data_nascimento": "2010-10-10",
                "parentesco": "filho", "sexo": "F", "telefone": False, "email": False,
                "foto": False}])
        linha = segundo.dependente_ids
        self.assertEqual(linha.situacao, "aguardando", linha.motivo)
        self.assertEqual(linha.vinculo_id, vinculo, "o MESMO vínculo do pedido encerrado")
        self.assertTrue(vinculo.aguardando_aprovacao)
        segundo.sudo().write({"estado": "pendente", "contrato_id": False,
                              "termo_ids": [(5, 0, 0)]})
        simular_termo_assinado(segundo)   # Q59: aprova com o termo assinado
        segundo.with_user(self.sec_a).action_aprovar()
        self.assertEqual(segundo.estado, "concluida")
        self.assertTrue(vinculo.ativo)
        self.assertEqual(linha.situacao, "incluido")
