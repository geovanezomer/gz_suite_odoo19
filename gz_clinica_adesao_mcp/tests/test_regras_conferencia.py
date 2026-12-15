# -*- coding: utf-8 -*-
"""A secretária da conferência fora do gateway MCP (INTA4, 16/10/2026; `pedidos_inta4.md` A.6).

O gz_mcp não tinha regra nos seus modelos, e os ACLs de `base.group_user` deixavam o usuário mínimo da
conferência ler (e apagar: 1,1,1,1) a trilha das ferramentas (`ai.tool.log`), ler as sessões e as
conversas do bot. As regras (`security/regras.xml`) negam todos os modelos do gz_mcp ao grupo da
conferência, com o par da "equipe" (quem também tem papel da clínica continua como antes).
"""
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica_adesao.tests.test_varredura_conferencia import NEGADOS_MCP, legiveis


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta4")
class TestMcpFechadoParaConferencia(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sec = new_test_user(cls.env, login="inta4_sec_mcp",
                                groups="gz_clinica_adesao.group_conferencia")
        cls.recepcao_que_confere = new_test_user(
            cls.env, login="inta4_recep_mcp",
            groups="base.group_user,gz_clinica.group_recepcao,gz_clinica_adesao.group_conferencia")
        cls.log = cls.env["ai.tool.log"].sudo().create({
            "source": "rpc", "call_label": "res.partner.read", "status": "success",
            "input_params": '{"args": [[1]]}'})

    def test_trilha_e_conversas_fechadas_para_ela(self):
        Log = self.env["ai.tool.log"].with_user(self.sec)
        self.assertFalse(Log.search([("id", "=", self.log.id)]))
        with self.assertRaises(AccessError):
            self.log.with_user(self.sec).read(["input_params"])
        with self.assertRaises(AccessError):
            self.log.with_user(self.sec).unlink()
        self.assertTrue(self.log.exists(), "a trilha não se apaga")
        self.assertFalse(set(legiveis(self.env, self.sec)) & set(NEGADOS_MCP),
                         "nenhum modelo do gateway MCP legível pela conferência")

    def test_recepcao_que_tambem_confere_ve_como_antes(self):
        Log = self.env["ai.tool.log"].with_user(self.recepcao_que_confere)
        self.assertEqual(Log.search([("id", "=", self.log.id)]), self.log)
