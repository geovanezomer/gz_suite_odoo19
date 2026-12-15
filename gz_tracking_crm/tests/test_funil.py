# -*- coding: utf-8 -*-
"""Etapa 2: os avanços do funil do CRM voltam ao Meta (Conversion Leads)."""
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_tracking")
class TestFunilParaOMeta(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env["website"].create({"name": "Landing Funil"})
        cls.site.sudo().write({"gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
                               "gz_trk_meta_token": "TOKEN", "gz_trk_exigir_consentimento": False})
        ICP = cls.env["ir.config_parameter"].sudo()
        ICP.set_param("gz_tracking.crm_ativo", "True")
        ICP.set_param("gz_tracking.crm_nome_crm", "Odoo Convsul")
        Estagio = cls.env["crm.stage"]
        cls.novo = Estagio.create({"name": "Novo (teste)", "sequence": -10})
        cls.qualificado = Estagio.create({"name": "Qualificado (teste)", "sequence": 900})
        cls.ganho = Estagio.create({"name": "Ganho (teste)", "sequence": 990, "is_won": True})
        Regra = cls.env["gz.tracking.crm.regra"].with_context(active_test=False)
        Regra._gz_sugerir()
        cls.regra_q = Regra.search([("stage_id", "=", cls.qualificado.id)])
        cls.regra_q.write({"evento": "QualifiedLead", "active": True})
        cls.Fila = cls.env["gz.tracking.event"]

    def _lead(self, **extra):
        vals = {"name": "Quero o cartão", "email_from": "ana@exemplo.com",
                "phone": "48999887766", "contact_name": "Ana Lima",
                "expected_revenue": 1200.0, "stage_id": self.novo.id,
                "gz_trk_website_id": self.site.id}
        vals.update(extra)
        return self.env["crm.lead"].create(vals)

    def _eventos(self, lead):
        return self.Fila.search([("origem", "=", "crm.lead,%s" % lead.id)])

    def test_regras_sugeridas(self):
        regra_g = self.env["gz.tracking.crm.regra"].search([("stage_id", "=", self.ganho.id)])
        self.assertEqual(regra_g.evento, "Purchase")
        self.assertTrue(regra_g.enviar_valor and regra_g.active)
        self.assertFalse(self.env["gz.tracking.crm.regra"].with_context(active_test=False)
                         .search([("stage_id", "=", self.novo.id)]),
                         "o primeiro estágio fica de fora: o Lead já sai do formulário")

    def test_avanco_no_formato_do_meta(self):
        lead = self._lead()
        lead.stage_id = self.qualificado
        ev = self._eventos(lead)
        self.assertEqual(ev.event_id, "QualifiedLead.lead%s" % lead.id)
        corpo = ev.payload
        self.assertEqual(corpo["action_source"], "system_generated")
        self.assertEqual(corpo["custom_data"]["event_source"], "crm")
        self.assertEqual(corpo["custom_data"]["lead_event_source"], "Odoo Convsul")
        self.assertNotIn("event_source_url", corpo)
        self.assertIn("em", corpo["user_data"])
        self.assertNotIn("value", corpo["custom_data"])   # só no estágio com valor

    def test_ir_e_voltar_nao_reenvia(self):
        lead = self._lead()
        for estagio in (self.qualificado, self.novo, self.qualificado):
            lead.stage_id = estagio
        self.assertEqual(len(self._eventos(lead)), 1)

    def test_venda_leva_o_valor(self):
        lead = self._lead()
        lead.stage_id = self.ganho
        ev = self._eventos(lead).filtered(lambda e: e.name == "Purchase")
        self.assertEqual(ev.payload["custom_data"]["value"], 1200.0)
        self.assertTrue(ev.payload["custom_data"]["currency"])

    def test_lead_sem_site_so_com_a_opcao(self):
        lead = self._lead(gz_trk_website_id=False)
        lead.stage_id = self.qualificado
        self.assertFalse(self._eventos(lead))
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("gz_tracking.crm_sem_origem", "True")
        ICP.set_param("gz_tracking.crm_site_padrao_id", str(self.site.id))
        lead2 = self._lead(gz_trk_website_id=False)
        lead2.stage_id = self.qualificado
        self.assertTrue(self._eventos(lead2))

    def test_sem_consentimento_nao_envia(self):
        self.site.write({"gz_trk_exigir_consentimento": True, "cookies_bar": True})
        lead = self._lead(gz_trk_consentimento=False)
        lead.stage_id = self.qualificado
        self.assertFalse(self._eventos(lead))
        lead2 = self._lead(gz_trk_consentimento=True)
        lead2.stage_id = self.qualificado
        self.assertTrue(self._eventos(lead2))

    def test_sem_identificador_nao_envia(self):
        lead = self._lead(email_from=False, phone=False)
        lead.stage_id = self.qualificado
        self.assertFalse(self._eventos(lead))

    def test_lead_id_do_formulario_de_anuncio(self):
        lead = self._lead(gz_trk_meta_lead_id="1234567890123456")
        lead.stage_id = self.qualificado
        self.assertEqual(self._eventos(lead).payload["user_data"]["lead_id"], 1234567890123456)

    def test_desligado_nao_envia(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_tracking.crm_ativo", "False")
        lead = self._lead()
        lead.stage_id = self.qualificado
        self.assertFalse(self._eventos(lead))

    def test_falha_nao_impede_mover_o_lead(self):
        lead = self._lead()
        with patch.object(type(self.env["gz.tracking"]), "_gz_emitir_interno",
                          side_effect=RuntimeError("quebrou")):
            lead.stage_id = self.qualificado
        self.assertEqual(lead.stage_id, self.qualificado)

    def test_evento_invalido_e_recusado(self):
        with self.assertRaises(ValidationError):
            self.regra_q.evento = "Qualificado com espaço"
