# -*- coding: utf-8 -*-
"""Opt-out global do Whats MKT na fila da clínica.

Auditoria 07/09/2026: o dispatch comparava o consentimento com
"opt_out" e o valor gravado pelo wl.consent é "opted_out" — a
checagem NUNCA disparava e paciente com opt-out recebia lembrete.
Corrigido com wl.consent.is_blocked(); este teste guarda a porta.
"""
from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_clinica_whatsapp")
class TestOptOutGlobalClinica(TransactionCase):

    def test_is_blocked_e_a_fonte_da_verdade(self):
        """A clínica e o MKT concordam sobre o que é bloqueado."""
        fone = "+5548966660001"
        Consent = self.env["wl.consent"]
        Consent.set_state(fone, "opted_out", "teste clínica")
        self.assertTrue(
            Consent.is_blocked(fone),
            "opted_out tem de bloquear — era este o bug")

    def test_dispatch_pula_paciente_com_optout(self):
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("gz_clinica_wa.enabled", "True")
        ICP.set_param("wl.test_mode", "False")
        ICP.set_param("wl.max_per_hour", "0")
        fone = "+5548966660002"
        self.env["wl.consent"].set_state(fone, "opted_out", "teste")

        Msg = self.env["gz.clinica.whatsapp.message"]
        rule = self.env["gz.clinica.whatsapp.rule"].search([], limit=1)
        consulta = self.env["gz.clinica.consulta"].search(
            [("estado", "not in", ("cancelada", "falta"))], limit=1)
        if not (rule and consulta):
            self.skipTest("base sem regra/consulta para exercitar")
        # janela horária ampla para o teste não depender da hora
        rule.write({"send_window_start": 0.0, "send_window_end": 24.0})
        msg = Msg.create({
            "rule_id": rule.id,
            "consulta_id": consulta.id,
            "phone": fone,
            "body": "lembrete de teste",
            "scheduled_at": fields.Datetime.now(),
            "state": "queued",
        })
        Msg._cron_dispatch()
        msg.invalidate_recordset()
        self.assertEqual(msg.state, "skipped")
        self.assertRegex(msg.skip_reason or "", r"(?i)opt-?(out|in)")  # a mensagem fala do opt-in (26/09/2026)
