# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestWlLeadPhoneNormalization(TransactionCase):
    """Testa a normalização/validação de telefone — usada por praticamente
    todo o módulo (campanhas, consentimento, sequências, funil). Regressão
    aqui quebra silenciosamente meia dúzia de funcionalidades."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.Lead = self.env["wl.lead"]

    def test_normalize_removes_non_digits(self):
        self.assertEqual(
            self.Lead.normalize_phone("(48) 99999-8888"), "5548999998888"
        )

    def test_normalize_brazil_without_ddi_gets_55_prefix(self):
        self.assertEqual(self.Lead.normalize_phone("48999998888"), "5548999998888")
        self.assertEqual(self.Lead.normalize_phone("4899998888"), "554899998888")

    def test_normalize_removes_00_international_prefix(self):
        self.assertEqual(
            self.Lead.normalize_phone("0055 48 99999-8888"), "5548999998888"
        )

    def test_normalize_already_normalized_stays_the_same(self):
        self.assertEqual(self.Lead.normalize_phone("5548999998888"), "5548999998888")

    def test_normalize_empty_returns_false(self):
        self.assertFalse(self.Lead.normalize_phone(""))
        self.assertFalse(self.Lead.normalize_phone(None))
        self.assertFalse(self.Lead.normalize_phone("abc"))

    def test_is_probable_whatsapp_phone_accepts_valid_brazilian_number(self):
        self.assertTrue(self.Lead.is_probable_whatsapp_phone("5548999998888"))

    def test_is_probable_whatsapp_phone_rejects_too_short(self):
        self.assertFalse(self.Lead.is_probable_whatsapp_phone("123"))

    def test_touch_inbound_creates_lead_if_none_exists(self):
        phone = "5548988887777"
        existing = self.Lead.search([("phone", "=", phone)])
        self.assertFalse(existing)

        lead = self.Lead.touch_inbound(phone)
        self.assertTrue(lead)
        self.assertEqual(lead.phone, phone)
        self.assertTrue(lead.last_inbound_at)

    def test_within_24h_window_true_for_unknown_phone(self):
        # Número nunca visto: assume-se dentro da janela (deixa a empresa
        # iniciar a conversa livremente).
        self.assertTrue(self.Lead.is_within_24h_window("5548977776666"))

    def test_within_24h_window_true_right_after_inbound(self):
        phone = "5548966665555"
        self.Lead.touch_inbound(phone)
        self.assertTrue(self.Lead.is_within_24h_window(phone))
