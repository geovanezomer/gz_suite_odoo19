# -*- coding: utf-8 -*-
"""FW1 (22/10/2026): a fila da clínica no modo restrito do WhatsApp.

No restrito, o automático vencido (lembrete, recall, regra) sai da fila como "Não enviado (modo
restrito)" sem chegar ao provedor; o envio manual (o "Enviar" da recepção, `manual=True`) sai; e
voltar ao Normal não solta o retido. Contra o código anterior, o despacho mandava tudo.
"""
from datetime import datetime
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged
from odoo.tests.common import freeze_time

from .test_regua_correcoes import PROVEDOR, _provedor_falso, _ReguaT6Comum


@tagged("post_install", "-at_install", "gz_up_fw1")
class TestFw1FilaClinica(_ReguaT6Comum, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_regua()

    def setUp(self):
        super().setUp()
        self.Msg.search([("state", "=", "queued")]).write({"state": "cancelled"})
        self.ICP = self.env["ir.config_parameter"].sudo()
        self.ICP.set_param("gz_whatsapp.modo_envio", "restrito")
        self.regra = self.Rule.create({
            "name": "Régua FW1", "company_id": self.empresa.id, "trigger_mode": "agendado",
            "anchor_field": "data_hora", "offset_value": -1, "offset_unit": "days",
            "send_window_start": 0.0, "send_window_end": 24.0, "requires_opt_in": False,
            "body": "Olá, até amanhã."})

    def _mensagem(self, manual=False):
        # uma consulta por mensagem: a fila tem índice único (regra, consulta)
        self._n = getattr(self, "_n", 0) + 1
        consulta = self._nova_consulta(data_hora=datetime(2030, 3, 15, 12 + self._n, 0))
        self.Msg.search([("consulta_id", "=", consulta.id)]).unlink()
        return self.Msg.create({
            "rule_id": self.regra.id, "consulta_id": consulta.id,
            "partner_id": self.paciente.id, "phone": self.paciente.phone,
            "body": "lembrete FW1", "scheduled_at": datetime(2030, 3, 1, 0, 0),
            "state": "queued", "manual": manual})

    def _despachar(self):
        provedor = _provedor_falso()
        with patch(PROVEDOR, return_value=provedor) as fabrica, \
                freeze_time("2030-03-14 15:00:00"):
            self.Msg._cron_dispatch()
        return provedor, fabrica

    def test_automatica_retida_e_nao_volta(self):
        automatica = self._mensagem()
        provedor, _fabrica = self._despachar()
        provedor.send_text.assert_not_called()
        provedor.send_interactive_buttons.assert_not_called()
        self.assertEqual(automatica.state, "restrito")
        self.assertIn("modo restrito", automatica.skip_reason)
        # voltar ao Normal não solta o retido
        self.ICP.set_param("gz_whatsapp.modo_envio", "normal")
        provedor, _fabrica = self._despachar()
        provedor.send_text.assert_not_called()
        self.assertEqual(automatica.state, "restrito")

    def test_manual_sai_no_restrito(self):
        automatica = self._mensagem()
        manual = self._mensagem(manual=True)
        provedor, fabrica = self._despachar()
        self.assertEqual(manual.state, "sent")
        self.assertEqual(automatica.state, "restrito")
        self.assertEqual(provedor.send_text.call_count, 1)
        self.assertTrue(fabrica.call_args.kwargs.get("liberado"))

    def test_teto_devolvido_quando_nada_sai(self):
        """Com tudo retido, a reserva do lote volta ao teto: o código e o manual não ficam sem
        orçamento por causa da rotina."""
        self._mensagem()
        self._despachar()
        logs = self.env["wl.send.log"].search([("source", "like", "gz_clinica_whatsapp%")])
        self.assertEqual(sum(logs.mapped("count")), 0)
