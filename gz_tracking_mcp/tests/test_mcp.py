# -*- coding: utf-8 -*-
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_tracking")
class TestFerramentasRastreamento(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Tool = cls.env["ai.tool"]
        cls.site = cls.env["website"].create({"name": "Site MCP Rastreamento"})

    def test_ferramentas_registradas(self):
        for nome, consentimento in (("rastreamento_ler", False), ("rastreamento_configurar", True),
                                    ("rastreamento_testar", False), ("rastreamento_eventos", False), ("rastreamento_crm", True),
                                    ("rastreamento_reenviar", False)):
            tool = self.Tool.search([("name", "=", nome)])
            self.assertEqual(len(tool), 1, nome)
            self.assertEqual(tool.requires_user_consent, consentimento, nome)

    def test_configurar_confere_formato_e_ler_esconde_token(self):
        r = self.Tool._gz_rastreamento_configurar({"website_id": self.site.id, "valores": {
            "gz_trk_ativo": True, "gz_trk_meta_pixel_id": "1863585014481219",
            "gz_trk_meta_token": "SEGREDO", "gz_trk_gtm_id": "GTM-W76S5ZPL"}})
        self.assertTrue(r["sucesso"])
        lido = self.Tool._gz_rastreamento_ler({"website_id": self.site.id})["sites"][0]
        self.assertEqual(lido["configuracao"]["gz_trk_meta_token"], "configurado")
        self.assertNotIn("SEGREDO", str(lido))
        for campo, ruim in (("gz_trk_gtm_id", "W76S5ZPL"), ("gz_trk_meta_pixel_id", "abc"),
                            ("gz_trk_nao_existe", "x")):
            with self.assertRaises(UserError):
                self.Tool._gz_rastreamento_configurar(
                    {"website_id": self.site.id, "valores": {campo: ruim}})

    def test_eventos_resumo(self):
        r = self.Tool._gz_rastreamento_eventos({"website_id": self.site.id})
        self.assertEqual(r["site"], self.site.name)
        self.assertIn("resumo", r)

    def test_crm_define_regra_pelo_nome_do_estagio(self):
        estagio = self.env["crm.stage"].create({"name": "Proposta (teste MCP)", "sequence": 950})
        r = self.Tool._gz_rastreamento_crm({"definir": {
            "ativo": True,
            "regras": [{"estagio": "proposta (teste mcp)", "evento": "Proposta", "ativo": True}]}})
        self.assertTrue(r["ativo"])
        regra = [x for x in r["regras"] if x["estagio_id"] == estagio.id][0]
        self.assertEqual(regra["evento"], "Proposta")
        self.assertTrue(regra["ativo"])
        with self.assertRaises(UserError):
            self.Tool._gz_rastreamento_crm({"definir": {"regras": [{"estagio": "Não existe"}]}})
