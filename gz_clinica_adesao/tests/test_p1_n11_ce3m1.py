# -*- coding: utf-8 -*-
"""FP1 (P1 da Gestão de Contratos, 22/10/2026): o aceite do contrato que se perdia (decisão A5:
corrigir daqui em diante; os aprovados desde 02/10, caso a caso).

* H8 / N11 — o pré-cadastro é assinado com o vínculo do titular ainda INATIVO; na aprovação, ativar
  o titular é a adesão nova do `gz_clinica` (`_gz_readesao`), que REABRE o aceite: o contrato ficava
  "pendente" e a multa de permanência, zero. Agora a aprovação reaplica o efeito da adesão assinada
  do pedido (com o PDF assinado como prova).
* H4 / Ce3-M1 — na INCLUSÃO, os dependentes entram no termo de ADESÃO do titular ainda na fila (a
  junção); recusado ou vencido esse termo, "Gerar novo termo" refazia só a inclusão e a adesão que o
  titular nunca assinou sumia (aceite "pendente" para sempre). Agora a adesão nasce de novo, com os
  dependentes.

Vermelhos (falham na `n67`): test_h8_aprovacao_mantem_o_aceite_da_assinatura,
test_h4_termo_novo_da_inclusao_com_juncao_refaz_a_adesao. Guardas: inclusão sem junção continua
gerando só a inclusão; titular com adesão assinada não ganha outra.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from ..models.adesao import TERMO_FORA
from .test_cadastro_titular import _foto
from .test_jornada import _Jornada
from .test_m2_funil_curto import _M2


def _adesoes_vivas(env, vinculo):
    return env["gz.contrato"].sudo().search([
        ("vinculo_id", "=", vinculo.id), ("estado", "not in", TERMO_FORA)]).filtered(
        lambda c: c._gz_eh_adesao() and not (c.estado != "assinado"
                                             and c.request_id.state == "vencido"))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fp1")
class TestP1Ce3M1(TransactionCase, _Jornada):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()

    def test_h4_termo_novo_da_inclusao_com_juncao_refaz_a_adesao(self):
        adesao = self._enviado()
        juncao = adesao.contrato_id
        self.assertTrue(juncao._gz_eh_adesao() and juncao.vinculo_id == self.vinculo,
                        "premissa: o termo do pedido é a adesão do titular com a junção")
        self._vencer(juncao)
        adesao.invalidate_recordset()
        self.assertEqual(adesao.termo_alerta, "vencido")
        self.assertEqual(self.vinculo.aceite_estado, "pendente")
        adesao.action_novo_termo()
        vivas = _adesoes_vivas(self.env, self.vinculo)
        self.assertTrue(vivas, "a adesão do titular sumiu no termo novo: %s" % (
            adesao._gz_termos().mapped(lambda c: (c.name, c.tipo_id.name, c.estado)),))
        nova = vivas.sorted("id")[-1]
        self.assertNotEqual(nova, juncao)
        self.assertEqual(nova.dependente_vinculo_ids, adesao.vinculo_ids,
                         "os dependentes do pedido entram na adesão nova")
        self.assertIn(nova, adesao._gz_termos())
        self.assertEqual(nova.request_id.state, "enviado")
        self._assinar(nova)
        self.vinculo.invalidate_recordset()
        self.assertEqual(self.vinculo.aceite_estado, "aceito")

    def test_h4_inclusao_sem_juncao_continua_so_a_inclusao(self):
        """Guarda: sem a adesão do titular no pedido, o termo novo é só a inclusão."""
        for termo in self.env["gz.contrato"].sudo().search([("vinculo_id", "=", self.vinculo.id)]):
            termo.envio_pendente = False
            termo.action_cancelar()
        adesao = self._enviado()
        inclusao = adesao.contrato_id
        self.assertFalse(inclusao._gz_eh_adesao())
        self._vencer(inclusao)
        adesao.action_novo_termo()
        self.assertFalse(_adesoes_vivas(self.env, self.vinculo))
        novo = adesao._gz_termo_para_assinar()
        self.assertTrue(novo and not novo._gz_eh_adesao())

    def test_h4_adesao_ja_assinada_nao_ganha_outra(self):
        """Guarda: assinada a adesão (junção), o termo novo de um complemento não refaz a adesão."""
        adesao = self._enviado()
        juncao = adesao.contrato_id
        self._assinar(juncao)
        self.assertFalse(adesao._gz_adesao_do_titular_a_refazer())


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fp1")
class TestP1N11(_M2, HttpCase):

    def test_h8_aprovacao_mantem_o_aceite_da_assinatura(self):
        plano = self.env["gz.clinica.plano.comercial"].sudo().search(
            [("convenio_id", "=", self.coop.id)], limit=1)
        plano.with_context(gz_plano_sem_versao=marca_do_servidor()).write(
            {"multa_modelo": "fixa", "multa_valor_fixo": 150.0})
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertTrue(self._assinar()["ok"])
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={"foto_conta": _foto()})["ok"])
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={
            "tipo_documento": "cnh", "foto_documento": _foto((20, 30, 200))})["ok"])
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={}, concluir=True)["ok"])
        self.env.invalidate_all()
        self.assertEqual(adesao.contrato_id.estado, "assinado")
        adesao.action_aprovar()
        self.env.invalidate_all()
        vinculo = adesao.titular_vinculo_id
        self.assertEqual(adesao.estado, "concluida")
        self.assertTrue(vinculo.ativo)
        self.assertEqual(vinculo.aceite_estado, "aceito", "N11: o aceite da assinatura se perdeu "
                                                          "na aprovação")
        self.assertEqual(vinculo.aceite_metodo, "assinatura")
        self.assertTrue(vinculo.aceite_documento, "o PDF assinado é a prova do aceite")
        # 0811q (CLI-5, Q7 do dono): nos 7 dias de desistência não há multa — confere 10 dias depois
        self.assertGreater(vinculo.gz_calcular_multa(fields.Date.today() + timedelta(days=10))[0], 0,
                           "sem aceite, a multa é zero")
