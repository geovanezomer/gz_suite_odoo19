# -*- coding: utf-8 -*-
"""R4e — os BAIXOs da auditoria funcional R4 (decisões do conselho):

* T.3-2: o aditivo e o termo de exclusão (pedidos que se encerram sozinhos na assinatura) NÃO
  disparam o aviso "… para aprovar" (notificação, e-mail "termo assinado", atividade "Conferir…")
  ao responsável; o pedido que vai para a conferência continua avisando;
* T.3-3: no Editar, o titular sem e-mail traz o ÚLTIMO motivo registrado do "Não tem e-mail"
  (editável), e o motivo do Editar fica registrado.

(T.3-1, o assistente de arquivar, em `test_r4_transicao`.)

Vermelhos contra `r4d`: lá o aditivo/exclusão avisava "para aprovar" e o motivo vinha vazio."""
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.tests.comum import contato_de_teste

from .comum_r4 import UC_NOVA, _R4

MOTIVO = "idosa, não usa e-mail"


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4eAchadosR4(_R4, HttpCase):

    def _avisos_para_aprovar(self, pedido):
        return pedido.sudo().message_ids.filtered(
            lambda m: "para aprovar" in (m.subject or "") or "Confira e aprove" in (m.body or ""))

    def _atividades_conferir(self, pedido):
        tipo = self.env.ref("gz_clinica_adesao.atividade_conferir")
        feitas = self.env["mail.message"].sudo().search(
            [("model", "=", pedido._name), ("res_id", "=", pedido.id),
             ("mail_activity_type_id", "=", tipo.id)])
        return pedido.sudo().activity_ids.filtered(lambda a: a.activity_type_id == tipo), feitas

    def test_aditivo_e_exclusao_assinados_nao_pedem_aprovacao(self):
        original = self._contrato_aprovado()
        # o controle: o pedido de adesão (vai para a conferência) avisou "para aprovar"
        self.assertTrue(self._avisos_para_aprovar(original))
        vinculo = original.titular_vinculo_id
        lia = self._familia(vinculo).filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        posicao = [d["vid"] for d in self.env["gz.recepcao.editar"]._gz_form(vinculo)[
            "dependentes"]].index(lia.id)
        _h, _r, confirmacao = self._editar(vinculo, foto=True, uc=UC_NOVA, conta_no_nome="1",
                                           ex={posicao: {"sai": "pedido_titular"}})
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        pedido = self._pedido_do_vinculo(vinculo)
        self.assertTrue(pedido.gz_rc_aditivo and pedido.gz_rc_exclusao)
        emails_antes = self.env["mail.mail"].sudo().search([]).ids
        self._como_pessoa(trecho="corrigiu o seu contrato")
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "concluida")
        self.assertFalse(self._avisos_para_aprovar(pedido), "nada a aprovar: sem o aviso")
        abertas, feitas = self._atividades_conferir(pedido)
        self.assertFalse(abertas or feitas, "sem a atividade \"Conferir…\" (nem fechada)")
        novos = self.env["mail.mail"].sudo().search([("id", "not in", emails_antes)])
        self.assertFalse(novos.filtered(lambda m: "para aprovar" in (m.subject or "")
                                        or "Confira e aprove" in (m.body_html or "")),
                         "sem e-mail \"para aprovar\" ao responsável")
        self.assertFalse(novos.filtered(lambda m: self.gestor.partner_id in m.recipient_ids
                                        and "assin" in (m.subject or "").lower()
                                        and pedido.name in (m.subject or "") + (m.body_html or "")),
                         "nem o e-mail \"termo assinado\" do pedido ao responsável")

    def test_editar_titular_sem_email_traz_o_ultimo_motivo(self):
        original = self._contrato_aprovado()
        vinculo = original.titular_vinculo_id
        # obra 0811 (R-SEG p2): arranjo pelo caminho do servidor (a trava do contato do titular)
        contato_de_teste(vinculo.paciente_id, email=False)
        original.sudo().write({"t_email": False, "t_sem_email_motivo": MOTIVO})
        Editar = self.env["gz.recepcao.editar"]
        self.assertEqual(Editar._gz_form(vinculo)["titular"]["motivo_email"], MOTIVO)
        html = self.url_open("/recepcao/contratos/editar/%d" % vinculo.id).text
        self.assertIn('value="%s"' % MOTIVO, html)
        # editável: o Editar com outro motivo registra o novo, e o próximo traz ele
        lia = self._familia(vinculo).filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        posicao = [d["vid"] for d in Editar._gz_form(vinculo)["dependentes"]].index(lia.id)
        _h, revisao, confirmacao = self._editar(
            vinculo, sem_email="1", motivo_email="não tem computador",
            ex={posicao: {"sai": "pedido_titular"}})
        self.assertTrue(confirmacao, revisao.text[-1500:])
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        pedido = self._pedido_do_vinculo(vinculo)
        self.assertEqual(pedido.t_sem_email_motivo, "não tem computador")
        self.assertEqual(Editar._gz_form(vinculo)["titular"]["motivo_email"], "não tem computador")
        # com e-mail: nada pré-preenchido
        contato_de_teste(vinculo.paciente_id, email="titular.r4e@convsul.test")
        self.assertEqual(Editar._gz_form(vinculo)["titular"]["motivo_email"], "")
