# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

from datetime import datetime, timedelta

from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestWlSequenceStepDelay(TransactionCase):
    """Testa o cálculo de data do próximo envio — em especial a âncora
    por data do evento (EVT-3), que resolve o problema de quem se
    inscreve com antecedências diferentes receber o lembrete em
    momentos diferentes em relação ao evento."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.sequence = self.env["wl.sequence"].create({
            "name": "Sequência de teste",
            "trigger_type": "manual",
        })

    def test_delay_delta_enrollment_never_negative(self):
        step = self.env["wl.sequence.step"].create({
            "sequence_id": self.sequence.id,
            "name": "Passo 1",
            "anchor_type": "enrollment",
            "delay_value": -5,
            "delay_unit": "days",
            "message_text": "oi",
        })
        # Mesmo pedindo -5, âncora de inscrição trava em 0 (não faz
        # sentido "antes" de quando a pessoa entrou na sequência).
        self.assertEqual(step._delay_delta(), timedelta(days=0))

    def test_delay_delta_event_anchor_allows_negative(self):
        step = self.env["wl.sequence.step"].create({
            "sequence_id": self.sequence.id,
            "name": "Lembrete antes do evento",
            "anchor_type": "event_start",
            "delay_value": -1,
            "delay_unit": "days",
            "message_text": "Falta 1 dia!",
        })
        self.assertEqual(step._delay_delta(), timedelta(days=-1))

    def test_compute_next_run_at_uses_event_date_not_enrollment_time(self):
        event = self.env["event.event"].create({
            "name": "Webinar de teste",
            "date_begin": datetime(2026, 8, 15, 20, 0, 0),
            "date_end": datetime(2026, 8, 15, 21, 0, 0),
        })
        sequence = self.env["wl.sequence"].create({
            "name": "Sequência com evento",
            "trigger_type": "joined_event",
            "trigger_event_id": event.id,
        })
        step = self.env["wl.sequence.step"].create({
            "sequence_id": sequence.id,
            "name": "1h antes",
            "anchor_type": "event_start",
            "delay_value": -1,
            "delay_unit": "hours",
            "message_text": "Começando em 1h!",
        })
        # Independente de "agora" (quando a pessoa se inscreveu), o
        # próximo envio deve ser sempre 1h antes do início do evento.
        fake_enrollment_time = datetime(2026, 7, 1, 10, 0, 0)  # 45 dias antes
        result = step._compute_next_run_at(sequence, fake_enrollment_time)
        self.assertEqual(result, datetime(2026, 8, 15, 19, 0, 0))

    def test_compute_next_run_at_falls_back_to_enrollment_without_event(self):
        step = self.env["wl.sequence.step"].create({
            "sequence_id": self.sequence.id,
            "name": "Passo normal",
            "anchor_type": "enrollment",
            "delay_value": 2,
            "delay_unit": "days",
            "message_text": "oi",
        })
        now = datetime(2026, 1, 1, 12, 0, 0)
        result = step._compute_next_run_at(self.sequence, now)
        self.assertEqual(result, datetime(2026, 1, 3, 12, 0, 0))
