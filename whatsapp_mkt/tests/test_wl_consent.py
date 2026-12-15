# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestWlConsent(TransactionCase):
    """Testa o filtro de consentimento — a peça de compliance mais crítica
    do módulo. Uma regressão aqui significa mandar campanha pra quem
    pediu pra sair, o pior cenário possível de LGPD/política da Meta."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.Consent = self.env["wl.consent"]
        self.env["ir.config_parameter"].sudo().set_param("wl.require_opt_in", "False")

    def test_default_state_is_unknown(self):
        self.assertEqual(self.Consent.get_state("5548911112222"), "unknown")

    def test_set_state_creates_record(self):
        self.Consent.set_state("5548911113333", "opted_in", source="teste")
        self.assertEqual(self.Consent.get_state("5548911113333"), "opted_in")

    def test_set_state_updates_existing_record_not_duplicates(self):
        phone = "5548911114444"
        self.Consent.set_state(phone, "opted_in")
        self.Consent.set_state(phone, "opted_out")
        records = self.Consent.search([("phone", "=", phone)])
        self.assertEqual(len(records), 1)
        self.assertEqual(records.state, "opted_out")

    def test_filter_allowed_phones_excludes_opted_out(self):
        allowed_phone = "5548911115555"
        blocked_phone = "5548911116666"
        self.Consent.set_state(blocked_phone, "opted_out", source="teste")

        result = self.Consent.filter_allowed_phones([allowed_phone, blocked_phone])
        self.assertIn(allowed_phone, result)
        self.assertNotIn(blocked_phone, result)

    def test_filter_allowed_phones_includes_unknown_by_default(self):
        # Sem "exigir opt-in", número nunca registrado passa.
        phone = "5548911117777"
        result = self.Consent.filter_allowed_phones([phone])
        self.assertIn(phone, result)

    def test_filter_allowed_phones_excludes_unknown_when_opt_in_required(self):
        self.env["ir.config_parameter"].sudo().set_param("wl.require_opt_in", "True")
        unknown_phone = "5548911118888"
        opted_in_phone = "5548911119999"
        self.Consent.set_state(opted_in_phone, "opted_in")

        result = self.Consent.filter_allowed_phones([unknown_phone, opted_in_phone])
        self.assertNotIn(unknown_phone, result)
        self.assertIn(opted_in_phone, result)

    def test_filter_allowed_phones_normalizes_before_comparing(self):
        # Telefone passado com formatação diferente do já cadastrado —
        # tem que casar mesmo assim (era o BUG-03).
        self.Consent.set_state("5548922221111", "opted_out")
        result = self.Consent.filter_allowed_phones(["(48) 92222-1111"])
        self.assertEqual(result, set())
