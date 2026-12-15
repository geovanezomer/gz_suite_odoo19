# -*- coding: utf-8 -*-
"""Inscrição em evento pelo site → CompleteRegistration (e Lead, se gratuita)."""
from types import SimpleNamespace
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_tracking")
class TestInscricao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env["website"].create({"name": "Site Eventos Teste"})
        cls.site.sudo().write({"gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
                               "gz_trk_meta_token": "TOKEN", "gz_trk_exigir_consentimento": False,
                               "gz_trk_ignorar_internos": False})
        agora = fields.Datetime.now()
        cls.evento = cls.env["event.event"].create({
            "name": "Workshop Teste", "date_begin": agora,
            "date_end": fields.Datetime.add(agora, hours=2)})

    def _requisicao_do_site(self):
        return SimpleNamespace(env=self.env, session={}, website=self.site,
                               httprequest=SimpleNamespace(
                                   path="/event/workshop-1/registration/confirm",
                                   cookies={}, headers={}, remote_addr="200.1.2.3",
                                   url="https://site/event"))

    def _inscrever(self, **extra):
        req = self._requisicao_do_site()
        vals = {"event_id": self.evento.id, "name": "Ana Lima",
                "email": "ana@exemplo.com", "phone": "48999887766"}
        vals.update(extra)
        Trk = type(self.env["gz.tracking"])
        with patch("odoo.addons.gz_tracking_event.models.event_registration.request", req), \
                patch("odoo.addons.gz_tracking.models.gz_tracking.request", req), \
                patch.object(Trk, "_gz_dados_visitante", return_value={}):
            return self.env["event.registration"].create(vals)

    def _eventos(self, reg):
        return self.env["gz.tracking.event"].search(
            [("origem", "=", "event.registration,%s" % reg.id)])

    def test_inscricao_gratuita_vira_registro_e_lead(self):
        reg = self._inscrever()
        nomes = sorted(self._eventos(reg).mapped("name"))
        self.assertEqual(nomes, ["CompleteRegistration", "Lead"])
        registro = self._eventos(reg).filtered(lambda e: e.name == "CompleteRegistration")
        self.assertEqual(registro.payload["custom_data"]["content_name"], "Workshop Teste")
        self.assertIn("em", registro.payload["user_data"])

    def test_sem_a_opcao_a_gratuita_nao_vira_lead(self):
        self.site.gz_trk_inscricao_lead = False
        reg = self._inscrever()
        self.assertEqual(self._eventos(reg).mapped("name"), ["CompleteRegistration"])

    def test_inscricao_feita_pela_equipe_nao_vira_evento(self):
        reg = self.env["event.registration"].create(
            {"event_id": self.evento.id, "name": "Pela equipe", "email": "x@y.com"})
        self.assertFalse(self._eventos(reg))
