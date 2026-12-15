# -*- coding: utf-8 -*-
"""Integração da onda a4 do autoatendimento (INTA4, 16/10/2026; `pedidos_inta4.md` §A).

* A.3 — `/my/dados` (portal do associado): o pedido dizia que `parceiro.gz_solicitacao_ids` já
  dava AccessError na `entrega-1610a` e que `parceiro.convenio_ids` passaria a dar com a AC5. NÃO
  procede: o parceiro vem de `request.env.user.partner_id`, e no Odoo 19 `Environment.user` devolve o
  usuário em `sudo` (`odoo/orm/environments.py`, "current user - sudoed") — o parceiro e o que se lê
  por ele já estão em `sudo`. O teste fica como GUARDA (a página abre, com o vínculo e a solicitação
  do próprio associado, com o cache esvaziado antes da requisição).
* A.5 — varredura de RPC residual no `gz_clinica`: no Odoo 19 o `call_kw` só barra método privado
  e não confere acesso aos ids. A API em Python do contrato (aceite, multa, cancelamento,
  transferência, código do aceite) passa a `@api.private`; o botão da assinatura do termo confere a
  escrita do vínculo antes do `sudo`.
"""
from odoo.tests import HttpCase, new_test_user, tagged

from .comum import marca_do_servidor

PRIVADO = "cannot be called remotely"
ACESSO = "odoo.exceptions.AccessError"


class _Rpc(HttpCase):

    def _rpc(self, usuario, modelo, metodo, args, botao=False):
        self.env.flush_all()
        self.env.invalidate_all()       # a requisição usa o cache da transação do teste
        self.authenticate(usuario.login, usuario.login)
        rota = "/web/dataset/call_button" if botao else "/web/dataset/call_kw"
        resposta = self.opener.post("%s%s/%s.%s" % (self.base_url(), rota, modelo, metodo), json={
            "id": 0, "jsonrpc": "2.0", "method": "call",
            "params": {"model": modelo, "method": metodo, "args": args, "kwargs": {}}})
        resposta.raise_for_status()
        dados = resposta.json()
        return dados.get("result"), (dados.get("error") or {}).get("data")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta4")
class TestPortalMeusDados(HttpCase):
    """A.3 (guarda): a página "Meus dados" abre para o associado, com os vínculos e as solicitações
    dele — depois da AC5 (vínculo só para `base.group_user`) e sem ACL de solicitação no portal."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.set_registry_readonly_mode(False)
        env = cls.env
        cls.portal = new_test_user(env, login="inta4_portal_dados", groups="base.group_portal")
        cls.portal.partner_id.write({"is_paciente": True, "data_nascimento": "1985-01-01", "name": "Associado Portal INTA4"})
        convenio = env["res.partner"].create({
            "name": "Cooperativa INTA4", "is_company": True, "is_convenio": True})
        env["gz.clinica.paciente.convenio"].with_context(gz_termos_desligados=marca_do_servidor()).create({
            "paciente_id": cls.portal.partner_id.id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-INTA4-77"})
        env["gz.clinica.solicitacao.cadastro"].sudo().create({
            "paciente_id": cls.portal.partner_id.id, "solicitante_id": cls.portal.partner_id.id,
            "tipo": "convenio", "convenio_id": convenio.id, "numero_identificacao": "SOL-INTA4-88"})
        (env.company | env["website"].search([]).company_id).write(
            {"gz_portal_permite_convenio": True})

    def test_meus_dados_abre_para_o_associado(self):
        # O cache da transação é o mesmo da requisição do teste: sem esvaziá-lo, os vínculos e as
        # solicitações criados acima seriam lidos do cache, sem conferência de acesso.
        self.env.flush_all()
        self.env.invalidate_all()
        self.authenticate(self.portal.login, self.portal.login)
        pagina = self.url_open("/my/dados")
        self.assertEqual(pagina.status_code, 200, "a página Meus dados quebrou para o associado")
        self.assertIn("UC-INTA4-77", pagina.text, "o vínculo do próprio associado")
        self.assertIn("SOL-INTA4-88", pagina.text, "a solicitação do próprio associado")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta4")
class TestRpcContratoClinica(_Rpc):
    """A.5: a API do contrato em Python não responde por RPC; o botão da assinatura confere antes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.portal = new_test_user(env, login="inta4_portal_rpc", groups="base.group_portal")
        cls.interno = new_test_user(env, login="inta4_interno_rpc", groups="base.group_user")
        cls.recepcao = new_test_user(env, login="inta4_recepcao_rpc",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        convenio = env["res.partner"].create({
            "name": "Cooperativa RPC INTA4", "is_company": True, "is_convenio": True})
        titular = env["res.partner"].create({"name": "Titular RPC INTA4", "is_paciente": True, "data_nascimento": "1985-01-01"})
        cls.vinculo = env["gz.clinica.paciente.convenio"].with_context(
            gz_termos_desligados=marca_do_servidor()).create({
                "paciente_id": titular.id, "convenio_id": convenio.id,
                "numero_identificacao": "UC-RPC-INTA4"})

    def test_api_do_contrato_e_privada(self):
        metodos = ("gz_registrar_aceite", "gz_aceite_reabrir", "gz_calcular_multa",
                   "gz_cancelar_contrato", "gz_transferir_titularidade",
                   "gz_enviar_codigo_aceite", "gz_confirmar_codigo_aceite")
        falhas = []
        for usuario in (self.portal, self.interno, self.recepcao):
            for metodo in metodos:
                resultado, erro = self._rpc(usuario, "gz.clinica.paciente.convenio", metodo,
                                            [self.vinculo.ids])
                if not erro or PRIVADO not in (erro.get("message") or ""):
                    falhas.append("%s → %s: %r" % (usuario.login, metodo,
                                                   erro and erro.get("message") or resultado))
        self.assertFalse(falhas, "API do contrato respondendo por RPC:\n  " + "\n  ".join(falhas))
        self.vinculo.invalidate_recordset()
        self.assertEqual(self.vinculo.aceite_estado, "pendente")
        self.assertTrue(self.vinculo.ativo)

    def test_assinatura_do_termo_so_para_quem_altera_o_vinculo(self):
        antes = self.env["gz.sign.request"].sudo().search_count([]) \
            if "gz.sign.request" in self.env else 0
        resultado, erro = self._rpc(self.interno, "gz.clinica.paciente.convenio",
                                    "action_gz_aceite_assinatura", [self.vinculo.ids], botao=True)
        self.assertTrue(erro, "o interno sem papel abriu a assinatura do termo: %r" % (resultado,))
        self.assertEqual(erro["name"], ACESSO, erro.get("message"))
        if "gz.sign.request" in self.env:
            self.assertEqual(self.env["gz.sign.request"].sudo().search_count([]), antes,
                             "nenhum pedido de assinatura nasceu pelo RPC")
