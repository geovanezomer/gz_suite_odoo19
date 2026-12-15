# -*- coding: utf-8 -*-
"""Liberação de acesso pelo assistente. Rodar: --test-tags gz_mcp_acessos"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_mcp.models.ai_tool import CHAVE_COMO, MARCA_MCP

NEGOCIO = "res.partner.category"


@tagged("post_install", "-at_install", "gz_mcp_acessos")
class TestAcessos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref("base.user_admin")
        cls.Tool = cls.env["ai.tool"].with_context(
            mcp_user_id=cls.admin.id, **{CHAVE_COMO: MARCA_MCP})
        cls.comum = cls.env["res.users"].create({
            "name": "Usuário comum MCP", "login": "comum_mcp_acessos",
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id])]})

    def setUp(self):
        super().setUp()
        # Estado limpo: uma regra preexistente do modelo (base com dados)
        # mudaria o que "revogar" deixa sobrando.
        self.env["ai.tool.access"].sudo().with_context(
            active_test=False).search([("model_name", "=", NEGOCIO)]).unlink()

    def _regra(self, nome):
        return self.env["ai.tool.access"].with_context(
            active_test=False).search([("model_name", "=", nome)], limit=1)

    def test_libera_leitura_com_motivo_e_historico(self):
        r = self.Tool._gz_acesso_liberar({
            "modelo": NEGOCIO, "motivo": "Conferir categorias de contato"})
        regra = self._regra(NEGOCIO)
        self.assertTrue(regra.active and regra.allow_read)
        self.assertIn("ler", r["operacoes"])
        self.assertIn("Conferir categorias", regra.gz_historico)

    def test_motivo_curto_e_recusado(self):
        with self.assertRaisesRegex(UserError, "motivo"):
            self.Tool._gz_acesso_liberar({"modelo": NEGOCIO, "motivo": "x"})

    def test_modelo_inexistente_sugere_parecidos(self):
        with self.assertRaisesRegex(UserError, "não existe"):
            self.Tool._gz_acesso_liberar({
                "modelo": "res.partner.categoriaa",
                "motivo": "Nome digitado errado de propósito"})

    def test_anexos_nunca_sao_liberados(self):
        with self.assertRaisesRegex(UserError, "não é liberado por ferramenta"):
            self.Tool._gz_acesso_liberar({
                "modelo": "ir.attachment", "motivo": "Tentativa de anexos"})

    def test_escrita_em_modelo_tecnico_e_recusada(self):
        with self.assertRaisesRegex(UserError, "escrita nunca"):
            self.Tool._gz_acesso_liberar({
                "modelo": "ir.cron", "operacoes": ["alterar"],
                "motivo": "Mudar o intervalo de uma rotina"})

    def test_leitura_em_modelo_tecnico_pode(self):
        self.Tool._gz_acesso_liberar({
            "modelo": "ir.cron", "motivo": "Diagnosticar rotina parada"})
        self.assertTrue(self._regra("ir.cron").allow_read)

    def test_escrita_de_negocio_expira_e_tem_teto(self):
        self.Tool._gz_acesso_liberar({
            "modelo": NEGOCIO, "operacoes": ["ler", "alterar"], "dias": 90,
            "motivo": "Corrigir nomes de categorias"})
        regra = self._regra(NEGOCIO)
        self.assertTrue(regra.allow_update)
        dias = (regra.gz_expira_em - fields.Datetime.now()).days
        self.assertTrue(29 <= dias <= 30, "Teto de 30 dias")

    def test_quem_nao_e_admin_nao_libera(self):
        tool = self.env["ai.tool"].with_context(
            mcp_user_id=self.comum.id, **{CHAVE_COMO: MARCA_MCP})
        with self.assertRaisesRegex(UserError, "administrador"):
            tool._gz_acesso_liberar({"modelo": NEGOCIO,
                                     "motivo": "Tentativa sem permissão"})

    def test_revogar_reduz_e_desativa(self):
        self.Tool._gz_acesso_liberar({
            "modelo": NEGOCIO, "operacoes": ["ler", "alterar"],
            "motivo": "Tarefa com escrita temporária"})
        self.Tool._gz_acesso_revogar({"modelo": NEGOCIO,
                                      "operacoes": ["alterar"]})
        regra = self._regra(NEGOCIO)
        self.assertFalse(regra.allow_update)
        self.assertFalse(regra.gz_expira_em)
        self.assertTrue(regra.active)
        self.Tool._gz_acesso_revogar({"modelo": NEGOCIO})
        self.assertFalse(regra.active)

    def test_rotina_expira_escrita_e_mantem_leitura(self):
        self.Tool._gz_acesso_liberar({
            "modelo": NEGOCIO, "operacoes": ["ler", "criar"],
            "motivo": "Criar categorias de teste"})
        regra = self._regra(NEGOCIO)
        regra.gz_expira_em = fields.Datetime.now() - timedelta(hours=1)
        self.env["ai.tool.access"]._cron_gz_acesso_expirar()
        self.assertFalse(regra.allow_create)
        self.assertTrue(regra.allow_read)

    def test_consultar_lista_liberados_e_proibidos(self):
        self.Tool._gz_acesso_liberar({
            "modelo": NEGOCIO, "motivo": "Aparecer na consulta"})
        r = self.Tool._gz_acessos_consultar({"filtro": "partner.category"})
        self.assertEqual(r["liberados"][0]["modelo"], NEGOCIO)
        self.assertIn("ir.attachment", r["nunca_liberaveis_pela_ferramenta"])

    def test_segredos_somem_da_leitura_pelo_mcp(self):
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("teste_mcp.api_key", "segredo123")
        icp.set_param("teste_mcp.intervalo", "4")
        pelo_mcp = self.env["ir.config_parameter"].with_user(
            self.admin).with_context(mcp_user_id=self.admin.id)
        chaves = pelo_mcp.search([("key", "like", "teste_mcp.")]).mapped("key")
        self.assertEqual(chaves, ["teste_mcp.intervalo"])
        segredo = icp.search([("key", "=", "teste_mcp.api_key")])
        lido = segredo.with_user(self.admin).with_context(
            mcp_user_id=self.admin.id).read(["key", "value"])
        self.assertEqual(lido[0]["value"], "*** oculto ***")
        icp.set_param("teste_mcp.api_key", "novo")
        self.assertEqual(icp.get_param("teste_mcp.api_key"), "novo",
                         "O código interno continua lendo e gravando")
