# -*- coding: utf-8 -*-
"""Confirmação da automação delegando ao selo único (tarefa T6, D12).

`gz_registrar_confirmacao(resposta)` continua aqui: o webhook do Whats
MKT a chama por duck typing (`whatsapp_mkt/controllers/wl_webhook.py`)
quando o paciente responde à régua de confirmação. O que mudou é QUEM
grava: ela só interpreta o texto e delega a `gz_marcar_confirmacao`, do
`gz_clinica` — o mesmo método do webhook da clínica, do portal e do botão
"Confirmado por telefone". Uma regra, um lugar.

Rodar: --test-tags gz_up_t6
"""
from datetime import datetime

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t6")
class TestConfirmacaoAutomacao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        cls.empresa.gz_validar_agenda_profissional = False
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Dra. Régua T6", "company_id": cls.empresa.id})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Régua T6", "is_paciente": True})

    def _consulta(self):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.profissional.id,
            "company_id": self.empresa.id,
            "data_hora": datetime(2030, 4, 10, 13, 0),
        })

    def test_sim_grava_no_selo_unico_pelo_whatsapp(self):
        """A resposta à régua chega pelo WhatsApp: o canal fica gravado."""
        consulta = self._consulta()
        self.assertTrue(consulta.gz_registrar_confirmacao("Sim, confirmo!"))
        self.assertEqual(consulta.gz_confirmada, "confirmada")
        self.assertEqual(consulta.gz_confirmada_canal, "whatsapp")
        self.assertTrue(consulta.gz_confirmada_em)

    def test_nao_vou_avisa_que_nao_vem(self):
        consulta = self._consulta()
        self.assertTrue(consulta.gz_registrar_confirmacao("não vou poder"))
        self.assertEqual(consulta.gz_confirmada, "desmarcou")
        self.assertEqual(consulta.gz_confirmada_canal, "whatsapp")
        self.assertIn(
            "não vem", consulta.message_ids[:1].body or "",
            "A recepção precisa ver no histórico que a vaga pode ser "
            "reoferecida")

    def test_texto_sem_sentido_nao_mexe_na_confirmacao(self):
        consulta = self._consulta()
        self.assertFalse(consulta.gz_registrar_confirmacao("talvez semana que vem"))
        self.assertFalse(consulta.gz_confirmada)

    def test_resposta_de_consulta_cancelada_nao_e_interpretada(self):
        """O "sim" atrasado não confirma consulta que já foi cancelada.

        O webhook registra a resposta no envio da régua de qualquer forma
        (`registrar_resposta`); aqui só não se finge uma confirmação.
        """
        consulta = self._consulta()
        consulta._gz_mudar_estado("cancelada")
        self.assertFalse(consulta.gz_registrar_confirmacao("sim"))
        self.assertFalse(consulta.gz_confirmada)

    def test_texto_do_paciente_vai_escapado_para_o_historico(self):
        """O texto do paciente entra no histórico como TEXTO, nunca como
        HTML: "%r" num corpo de mensagem sem Markup quebrava a quebra de
        linha e, com Markup, abriria a porta para marcação vinda de fora."""
        consulta = self._consulta()
        consulta.gz_registrar_confirmacao("não vou <b>mesmo</b>")
        corpo = str(consulta.message_ids[:1].body or "")
        self.assertNotIn("<b>mesmo</b>", corpo)
        self.assertIn("&lt;b&gt;mesmo", corpo)
        self.assertIn("<br>", corpo.replace("<br/>", "<br>"))
