# -*- coding: utf-8 -*-
"""Toda mensagem enviada por WhatsApp aparece no portal — e só ela.

A regra é de 30/08/2026: as notificações do portal são as MESMAS do
WhatsApp. O que este arquivo protege são os três casos de borda que
tornam isso correto em vez de aproximado.
"""
from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_portal_espelho")
class TestEspelhoWhatsapp(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Notif = cls.env["gz.clinica.notificacao"]
        cls.Msg = cls.env["gz.clinica.whatsapp.message"]
        cls.icp = cls.env["ir.config_parameter"].sudo()
        cls.paciente = cls.env["res.partner"].create({
            "name": "Espelho WA (teste)", "is_paciente": True,
            "phone": "+5548999991111",
        })
        cls.regra = cls.env["gz.clinica.whatsapp.rule"].search([], limit=1)

    def setUp(self):
        super().setUp()
        # Fora do modo de teste: nele o WhatsApp desvia tudo para um
        # telefone único, e espelhar seria vazar mensagem de outra
        # pessoa para o paciente real.
        self.icp.set_param("gz_clinica_wa.test_mode", "False")

    def _mensagem(self, estado="queued"):
        return self.Msg.create({
            "partner_id": self.paciente.id,
            "phone": self.paciente.phone,
            "body": "Sua consulta é amanhã às 14:30.",
            "state": estado,
            "rule_id": self.regra.id if self.regra else False,
            "company_id": self.env.company.id,
        })

    def _notificacoes(self):
        return self.Notif.search([("paciente_id", "=", self.paciente.id)])

    # ══════════════════════════════════════════════════════════════════
    def test_enviada_vira_notificacao(self):
        msg = self._mensagem()
        self.assertFalse(self._notificacoes(),
                         "Espelhou antes de enviar.")
        msg.write({"state": "sent", "sent_at": fields.Datetime.now()})
        notif = self._notificacoes()
        self.assertTrue(notif, "A mensagem enviada não virou notificação.")
        self.assertIn("14:30", notif[0].corpo,
                      "O corpo do WhatsApp precisa vir junto: quem "
                      "apagou a conversa relê aqui.")
        self.assertEqual(notif[0].estado, "nao_lida")

    def test_enfileirada_nao_espelha(self):
        """Entre `queued` e `sent` há janela, opt-in, throttle e orçamento.

        Muita coisa é enfileirada e nunca sai. Espelhar antes faria o
        portal mostrar aviso que o paciente não recebeu — e ele iria à
        clínica achando que confirmou algo.
        """
        self._mensagem(estado="queued")
        self.assertFalse(self._notificacoes())

    def test_modo_teste_nao_espelha(self):
        """Em teste tudo é desviado para um telefone único.

        Postar isso no portal do paciente real seria mostrar a ele a
        mensagem de outra pessoa.
        """
        self.icp.set_param("gz_clinica_wa.test_mode", "True")
        msg = self._mensagem()
        msg.write({"state": "sent"})
        self.assertFalse(self._notificacoes())

    def test_write_posterior_nao_duplica(self):
        """`provider_message_id` e `retry_count` chegam depois do `sent`.

        Sem comparar o estado ANTERIOR, cada um desses `write` criaria
        outra notificação.
        """
        msg = self._mensagem()
        msg.write({"state": "sent"})
        msg.write({"provider_message_id": "abc123"})
        msg.write({"retry_count": 1})
        self.assertEqual(len(self._notificacoes()), 1)

    def test_falha_ao_espelhar_nao_reverte_o_envio(self):
        """A mensagem JÁ FOI ENTREGUE.

        Estourar aqui reverteria o `write` que marca `sent`, e o cron a
        reenviaria — o paciente receberia duas vezes por causa de uma
        falha do portal.
        """
        import unittest.mock as mock
        msg = self._mensagem()
        with mock.patch.object(
                type(self.Notif), "gz_notificar",
                side_effect=Exception("falha simulada")):
            msg.write({"state": "sent"})
        msg.invalidate_recordset(["state"])
        self.assertEqual(msg.state, "sent",
                         "A falha do portal reverteu o envio.")

    def test_expurgo_apaga_por_idade_lida_ou_nao(self):
        """Noventa dias, lida ou não — regra de 30/08/2026.

        Lembrete de consulta de três meses atrás não vira útil por não
        ter sido aberto: vira lixo que empurra o recente para baixo. O
        registro de que foi ENVIADA continua em
        `gz.clinica.whatsapp.message`.
        """
        from datetime import timedelta
        msg = self._mensagem()
        msg.write({"state": "sent"})
        notif = self._notificacoes()[0]
        self.env.cr.execute(
            "UPDATE gz_clinica_notificacao SET create_date = %s WHERE id = %s",
            (fields.Datetime.now() - timedelta(days=120), notif.id))
        notif.invalidate_recordset()
        self.Notif._cron_gz_expurgar()
        self.assertFalse(notif.exists(),
                         "Notificação de 120 dias deveria ter sumido.")
