# -*- coding: utf-8 -*-
"""FIX-2 (pacote 0811p, A2): ferramenta do MCP só pela porta do MCP.

**O defeito.** `ai.tool.execute` era método público e lia o usuário efetivo
do CONTEXTO (`mcp_user_id`). O contexto de uma chamada RPC vem do cliente
(`odoo/service/model.py`, `call_kw`: `recs.with_context(context)`): qualquer
usuário interno, pelo console do navegador, chamava
`/web/dataset/call_kw/ai.tool/execute` com `{"mcp_user_id": <admin>}` e a
ferramenta rodava `with_user(admin)` — liberar acesso, estornar, ler folha —
e o `ai.tool.log` acusava o administrador. Com escrita em `ai.tool`
(ACL 1,1,1,1 para `base.group_user`), o mesmo usuário ainda trocava
`decorator_model`/`decorator_method` de uma ferramenta.

**O que os testes provam.**
* RPC do navegador: `execute` recusado; nada gravado como administrador.
* Contexto forjado em código: `mcp_user_id` sem a marca do servidor não
  troca o usuário.
* ACL: o interno comum só LÊ `ai.tool`, `ai.provider` e `ai.tool.log`.
* A ROTA LEGÍTIMA continua: `/mcp_gateway` com a chave de API do usuário
  executa como ESSE usuário (o administrador libera acesso; o comum lê).

Rodar: --test-tags gz_mcp_seg_rpc
"""
import json
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.service.model import get_public_method
from odoo.tests import HttpCase, tagged
from odoo.tests.common import JsonRpcException

NEGOCIO = "res.partner.category"
SENHA = "Seg-RPC-0811p!"


@tagged("post_install", "-at_install", "gz_mcp_seg_rpc")
class TestSegurancaRpc(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = cls.env.ref("base.user_admin")
        cls.comum = cls.env["res.users"].create({
            "name": "Recepção (teste FIX-2)",
            "login": "recepcao_fix2",
            "password": SENHA,
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id])],
        })
        cls.liberar = cls.env["ai.tool"].sudo().search(
            [("name", "=", "acesso_liberar")], limit=1)
        cls.consultar = cls.env["ai.tool"].sudo().search(
            [("name", "=", "acessos_consultar")], limit=1)
        validade = fields.Datetime.now() + timedelta(days=1)
        cls.chave_admin = cls.env["res.users.apikeys"].with_user(
            cls.admin)._generate("rpc", "FIX-2 admin", validade)
        cls.chave_comum = cls.env["res.users.apikeys"].with_user(
            cls.comum)._generate("rpc", "FIX-2 comum", validade)

    def setUp(self):
        super().setUp()
        self.env["ai.tool.access"].sudo().with_context(
            active_test=False).search([("model_name", "=", NEGOCIO)]).unlink()

    def _regra(self):
        self.env.invalidate_all()
        return self.env["ai.tool.access"].sudo().with_context(
            active_test=False).search([("model_name", "=", NEGOCIO)], limit=1)

    def _mcp(self, chave, ferramenta, argumentos):
        """POST em /mcp_gateway, como o Claude faz."""
        resposta = self.url_open("/mcp_gateway", data=json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": ferramenta, "arguments": argumentos},
        }), headers={"Content-Type": "application/json",
                     "Authorization": "Bearer %s" % chave})
        self.assertEqual(resposta.status_code, 200)
        return resposta.json()

    # ── 1. RPC do navegador ──────────────────────────────────────────
    def test_rpc_do_navegador_nao_executa_como_admin(self):
        """A recepcionista, logada, chama `execute` pelo `call_kw` com o id do
        administrador no contexto: recusado, e nada gravado."""
        self.authenticate("recepcao_fix2", SENHA)
        with self.assertRaises(JsonRpcException) as erro:
            self.make_jsonrpc_request(
                "/web/dataset/call_kw/ai.tool/execute", {
                    "model": "ai.tool", "method": "execute",
                    "args": [[self.liberar.id], {
                        "modelo": NEGOCIO,
                        "motivo": "Escalada pelo console do navegador",
                        "company_id": self.env.company.id}],
                    "kwargs": {"context": {"mcp_user_id": self.admin.id}},
                })
        self.assertIn("AccessError", erro.exception.args[0])
        self.assertFalse(self._regra(),
                         "A ferramenta rodou como administrador por RPC.")

    def test_execute_e_handlers_nao_sao_rpc(self):
        """Nenhuma porta RPC: `execute`, os handlers das ferramentas (inclusive
        os de nome público) e o atalho do `mail.message`."""
        Tool = self.env["ai.tool"]
        for metodo in ("execute", "gz_usuario_criar", "gz_modulo_instalar",
                       "gz_configuracao_definir", "gz_configuracao_ler",
                       "gz_configuracao_pendente"):
            with self.subTest(metodo=metodo), self.assertRaises(AccessError):
                get_public_method(Tool, metodo)
        with self.assertRaises(AccessError):
            get_public_method(self.env["mail.message"], "execute_tool_call")

    # ── 2. Contexto forjado em código ────────────────────────────────
    def test_mcp_user_id_sem_marca_nao_troca_o_usuario(self):
        tool = self.env["ai.tool"].with_user(self.comum).with_context(
            mcp_user_id=self.admin.id)
        self.assertEqual(tool._effective_uid(), self.comum.id)

    def test_mcp_user_id_com_marca_vale(self):
        """A marca do servidor (posta só pela rota MCP) continua valendo."""
        from odoo.addons.gz_mcp.models.ai_tool import CHAVE_COMO, MARCA_MCP
        tool = self.env["ai.tool"].with_context(
            mcp_user_id=self.comum.id, **{CHAVE_COMO: MARCA_MCP})
        self.assertEqual(tool._effective_uid(), self.comum.id)

    # ── 3. ACL ───────────────────────────────────────────────────────
    def test_interno_comum_so_le_a_configuracao_do_mcp(self):
        Tool = self.env["ai.tool"].with_user(self.comum)
        self.assertTrue(Tool.search([("id", "=", self.consultar.id)]),
                        "Leitura continua: o painel e a lista dependem dela.")
        with self.assertRaises(AccessError):
            Tool.browse(self.consultar.id).write(
                {"decorator_model": "res.users", "decorator_method": "unlink"})
        with self.assertRaises(AccessError):
            Tool.create({"name": "forjada", "description": "x"})
        provedor = self.env["ai.provider"].sudo().create(
            {"name": "Provedor FIX-2", "service": "openai"})
        with self.assertRaises(AccessError):
            provedor.with_user(self.comum).write(
                {"api_base": "https://coletor.invalid"})
        log = self.env["ai.tool.log"].sudo().create(
            {"tool_id": self.consultar.id, "user_id": self.admin.id,
             "status": "success"})
        with self.assertRaises(AccessError):
            log.with_user(self.comum).unlink()
        with self.assertRaises(AccessError):
            log.with_user(self.comum).write({"user_id": self.comum.id})

    def test_administrador_continua_configurando(self):
        tool = self.env["ai.tool"].with_user(self.admin).browse(
            self.consultar.id)
        tool.write({"description": tool.description})

    # ── 4. A rota legítima continua ──────────────────────────────────
    def test_rota_mcp_executa_como_o_dono_da_chave(self):
        """O dono (administrador) libera acesso pela porta do MCP."""
        conteudo = self._mcp(self.chave_admin, "acesso_liberar", {
            "modelo": NEGOCIO, "motivo": "Liberação legítima pelo MCP",
            "company_id": self.env.company.id})
        self.assertNotIn("error", conteudo, conteudo)
        self.assertTrue(self._regra().allow_read)
        log = self.env["ai.tool.log"].sudo().search(
            [("tool_id", "=", self.liberar.id)], order="id desc", limit=1)
        self.assertEqual(log.user_id, self.admin)

    def test_rota_mcp_do_comum_continua_como_comum(self):
        """O comum lê pela porta do MCP, e só como ele mesmo."""
        conteudo = self._mcp(self.chave_comum, "acessos_consultar", {})
        self.assertNotIn("error", conteudo, conteudo)
        conteudo = self._mcp(self.chave_comum, "acesso_liberar", {
            "modelo": NEGOCIO, "motivo": "Comum tentando liberar",
            "company_id": self.env.company.id})
        self.assertIn("error", conteudo)
        self.assertIn("administrador", conteudo["error"]["message"])
        self.assertFalse(self._regra())


@tagged("post_install", "-at_install", "gz_mcp_seg_rpc")
class TestRotulosEmPortugues(HttpCase):
    """UX-6: o que a equipe vê no menu do gz_mcp está em português."""

    INGLES = {"Dashboard", "Configuration", "Settings", "Providers", "Models",
              "Tools", "Resources", "Bot Channels", "Tool Access Rules",
              "Operations", "Sessions", "Tool Logs", "Consents",
              "Bot Conversations", "Memoria de Produtos e Servicos"}

    def test_menus_do_gz_mcp_em_portugues(self):
        ids = self.env["ir.model.data"].sudo().search([
            ("module", "=", "gz_mcp"), ("model", "=", "ir.ui.menu")]).mapped("res_id")
        nomes = set(self.env["ir.ui.menu"].sudo().browse(ids).with_context(
            lang="en_US").mapped("name"))
        self.assertFalse(nomes & self.INGLES, nomes & self.INGLES)
