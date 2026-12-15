# -*- coding: utf-8 -*-
"""R4b → R4c: a exclusão de dependente pela área, ASSINADA pelo titular, gera o aviso à cooperativa
(a cobrança na conta de luz muda). R4b criava a tarefa para os responsáveis; o dono decidiu (R4c)
que esse aviso é MANUAL: nenhuma atividade, só o LEMBRETE "exclusão de <dependente> da UC X" na área
(`test_r4c_lembrete_cooperativa`).

Vermelho contra `r4`: nada avisava; contra `r4c`: a tarefa era atividade."""
from odoo.tests import HttpCase, tagged

from .comum_r4 import UC_ATUAL, _R4


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4bExclusaoCooperativa(_R4, HttpCase):

    def test_exclusao_assinada_avisa_a_cooperativa(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        lia = self._familia(vinculo).filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        posicao = [d["vid"] for d in self.env["gz.recepcao.editar"]._gz_form(vinculo)[
            "dependentes"]].index(lia.id)
        _h, _r, confirmacao = self._editar(vinculo, ex={posicao: {"sai": "pedido_titular"}})
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        pedido = self._pedido_do_vinculo(vinculo)
        termo = pedido._gz_termo_para_assinar()
        self.assertFalse(pedido.gz_rc_coop_lembrete, "só na assinatura")
        self._como_pessoa(trecho="corrigiu o seu contrato")
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        self.assertFalse(lia.ativo)
        self.assertFalse(termo.activity_ids.filtered(lambda a: a.user_id == self.gestor),
                         "R4c: sem atividade")
        self.assertEqual(pedido.gz_rc_coop_lembrete,
                         "exclusão de Lia Pereira Dias da UC %s" % UC_ATUAL)
        self.assertEqual(pedido.estado, "concluida")
        self.assertIn("avise a cooperativa", " ".join(pedido.message_ids.mapped("body")))
