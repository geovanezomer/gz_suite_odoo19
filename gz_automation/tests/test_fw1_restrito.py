# -*- coding: utf-8 -*-
"""FW1 (22/10/2026): automação de CRM e régua no modo restrito do WhatsApp.

Resposta automática de CRM e mensagem de régua são envio automático: no restrito não chegam ao
provedor; o CRM registra "Não enviado (WhatsApp restrito)" (e não "teto por hora", que a rotina
de retentar mandaria depois, em rajada); a régua grava "falhou" com o motivo e não tenta de novo.
Contra o código anterior, as duas iam ao provedor.
"""
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

PROVEDOR_CRM = "odoo.addons.gz_automation.models.gz_crm_automation_whatsapp.get_provider"
PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"


@tagged("post_install", "-at_install", "gz_up_fw1")
class TestFw1Automacao(TransactionCase):

    def setUp(self):
        super().setUp()
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("gz_whatsapp.modo_envio", "restrito")
        ICP.set_param("wl.test_mode", "False")
        ICP.set_param("wl.max_per_hour", "0")

    def test_crm_nao_envia_e_nao_fica_para_retentar(self):
        regra = self.env["gz.crm.automation"].create({
            "name": "FW1", "trigger_keyword": "fw1", "send_email": False, "send_whatsapp": True,
            "whatsapp_body": "Olá {nome}"})
        lead = self.env["crm.lead"].create({"name": "Lead FW1", "phone": "+5548999990033"})
        log_vals, erros = {"whatsapp_status": "skipped"}, []
        provedor = MagicMock()
        with patch(PROVEDOR_CRM, return_value=provedor):
            saiu = regra._gz_enviar_whatsapp(lead, {"nome": "Lead"}, log_vals, erros)
        self.assertFalse(saiu)
        provedor.send_text.assert_not_called()
        self.assertEqual(log_vals["whatsapp_status"], "restrito")
        self.assertTrue(any("modo restrito" in e for e in erros))

    def test_regua_nao_envia_e_registra_o_motivo(self):
        opcoes = [c for c, _r in self.env["gz.evento.fonte"]._gz_selection_fontes() if c]
        if not opcoes:
            self.skipTest("nenhuma fonte de evento registrada")
        regua = self.env["gz.regua"].create({
            "name": "FW1", "fonte": opcoes[0], "canal": "whatsapp", "corpo": "oi"})
        parceiro = self.env["res.partner"].create({"name": "Alvo FW1"})
        fonte = {"quando": lambda rec: fields.Datetime.now(),
                 "parceiro": lambda rec: parceiro,
                 "telefone": lambda rec: "+5548955550033"}
        provedor = MagicMock()
        with patch(PROVEDOR, return_value=provedor):
            self.assertFalse(regua._enviar(parceiro, fonte))
        provedor.send_text.assert_not_called()
        envio = self.env["gz.regua.envio"].search([("regua_id", "=", regua.id)])
        self.assertEqual(envio.state, "falhou")
        self.assertIn("modo restrito", envio.erro)
        self.assertTrue(regua._ja_enviou(parceiro), "não tenta de novo depois")
