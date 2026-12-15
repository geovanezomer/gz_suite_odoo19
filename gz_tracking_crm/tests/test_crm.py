# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_tracking")
class TestLead(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env["website"].create({"name": "Landing Teste"})
        cls.site.sudo().write({"gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
                               "gz_trk_meta_token": "TOKEN", "gz_trk_exigir_consentimento": False})

    def test_lead_criado_a_mao_nao_e_conversao_do_site(self):
        lead = self.env["crm.lead"].create({"name": "Contato manual", "email_from": "x@y.com"})
        self.assertFalse(self.env["gz.tracking.event"].search([("origem", "=", "crm.lead,%s" % lead.id)]))

    def test_lead_do_formulario_vira_evento_com_dados(self):
        from types import SimpleNamespace
        lead = self.env["crm.lead"].create({
            "name": "Quero o cartão", "email_from": "ana@exemplo.com",
            "phone": "48999887766", "contact_name": "Ana Lima"})
        self.site.gz_trk_ignorar_internos = False   # o teste roda como usuário interno
        req = SimpleNamespace(env=self.env, session={}, website=self.site,
                              httprequest=SimpleNamespace(
                                  path="/website/form/crm.lead", cookies={}, headers={},
                                  remote_addr="200.1.2.3", url="https://site/contato"))
        Trk = type(self.env["gz.tracking"])
        with patch("odoo.addons.gz_tracking_crm.models.crm_lead.request", req), \
                patch("odoo.addons.gz_tracking.models.gz_tracking.request", req), \
                patch.object(Trk, "_gz_dados_visitante", return_value={}):
            lead._gz_trk_lead()
        ev = self.env["gz.tracking.event"].search([("origem", "=", "crm.lead,%s" % lead.id)])
        self.assertEqual(ev.name, "Lead")
        self.assertEqual(ev.event_id, "Lead.lead%s" % lead.id)
        self.assertIn("em", ev.payload["user_data"])
        self.assertIn("fn", ev.payload["user_data"])
        self.assertEqual(ev.payload["user_data"]["client_ip_address"], "200.1.2.3")
        # E o navegador recebe o MESMO id, para o Pixel deduplicar.
        self.assertEqual(req.session["gz_trk_eventos"][0]["id"], ev.event_id)


@tagged("post_install", "-at_install", "gz_tracking")
class TestLeadDaEquipe(TransactionCase):
    """Auditoria de 27/09/2026: lead criado pela equipe no Odoo."""

    def test_equipe_cria_lead_sem_erro_sem_evento_sem_origem_alheia(self):
        from types import SimpleNamespace
        req = SimpleNamespace(env=self.env, session={}, httprequest=SimpleNamespace(
            path="/web/dataset/call_kw/crm.lead/web_save",
            cookies={"gz_trk_attr": '{"l": {"s": "funcionario"}}'},
            headers={}, remote_addr="10.0.0.1", url="http://odoo/web"))
        with patch("odoo.addons.gz_tracking_crm.models.crm_lead.request", req), \
                patch("odoo.addons.gz_tracking.models.gz_tracking.request", req), \
                patch("odoo.addons.gz_tracking.models.atribuicao.request", req):
            lead = self.env["crm.lead"].create({"name": "Lead manual"})   # antes: AttributeError
        self.assertFalse(lead.gz_trk_ultimo_toque)
        self.assertFalse(self.env["gz.tracking.event"].search([("origem", "=", "crm.lead,%s" % lead.id)]))
