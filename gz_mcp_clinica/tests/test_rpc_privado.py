# -*- coding: utf-8 -*-
"""RPC do `gz_mcp_clinica` (AC8, onda a5 — reauditoria 16/10/2026).

`ai.tool.access.gz_clinica_cobertura` lê os menus das Configurações e a allowlist do MCP em `sudo`
(o que o gateway pode ler, criar, editar e excluir em cada modelo). Era público: no Odoo 19 o
`call_kw` não confere nada além do nome, e o portal ou qualquer interno lia por RPC a configuração
de acesso do MCP. Quem chama é só Python (o teste de cobertura; nenhuma tela, JS, dado, controller
nem ferramenta do MCP registra o nome) → `@api.private`.

Vermelhos (falham em `entrega-1610a`): test_cobertura_e_privada, test_cobertura_nao_responde_por_rpc.
Guarda: test_cobertura_continua_em_python.
"""
from odoo.exceptions import AccessError
from odoo.service.model import get_public_method
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac8")
class TestCoberturaRpc(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.portal = new_test_user(cls.env, login="ac8_mcp_portal", groups="base.group_portal")
        cls.interno = new_test_user(cls.env, login="ac8_mcp_interno", groups="base.group_user")

    def test_cobertura_e_privada(self):
        with self.assertRaises(AccessError):
            get_public_method(self.env["ai.tool.access"], "gz_clinica_cobertura")

    def test_cobertura_nao_responde_por_rpc(self):
        respostas = {}
        for usuario in (self.portal, self.interno):
            self.authenticate(usuario.login, usuario.login)
            try:
                resultado = self.make_jsonrpc_request(
                    "/web/dataset/call_kw/ai.tool.access/gz_clinica_cobertura",
                    {"model": "ai.tool.access", "method": "gz_clinica_cobertura",
                     "args": [], "kwargs": {}})
            except JsonRpcException:
                continue
            respostas[usuario.login] = (resultado or {}).get("resumo")
        self.assertFalse(respostas, "a cobertura do MCP respondeu por RPC: %s" % respostas)

    def test_cobertura_continua_em_python(self):
        """Guarda: a chamada Python (teste de cobertura, conversa do administrador) continua."""
        resposta = self.env["ai.tool.access"].gz_clinica_cobertura()
        self.assertIn("resumo", resposta)
