# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_opcoes")
class TestOpcoesMcp(TransactionCase):

    def test_desmarcar_a_lista_de_ferramentas_desliga(self):
        self.env["res.config.settings"].create(
            {"mcp_enforce_tool_allowlist": False}).execute()
        self.assertFalse(self.env["ai.tool"]._allowlist_enforced())
        self.assertFalse(self.env["res.config.settings"].create(
            {}).mcp_enforce_tool_allowlist)

    def test_sincronizacao_de_nfe_segue_o_agendador(self):
        cron = self.env.ref("gz_mcp.cron_gz_nfe_sincronizar",
                            raise_if_not_found=False)
        if not cron:
            self.skipTest("agendador de NF-e ausente")
        self.env["res.config.settings"].create(
            {"gz_nfe_sync_ativo": False}).execute()
        self.assertFalse(cron.active)
        self.assertFalse(self.env["res.config.settings"].create(
            {}).gz_nfe_sync_ativo)
        # Salvar outra coisa não religa.
        self.env["res.config.settings"].create({}).execute()
        self.assertFalse(cron.active)
