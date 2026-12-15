# -*- coding: utf-8 -*-
"""FE3b (19/10/2026, entrega 1910a): as travas de `create` conferem o registro CRIADO (E3-1).

O Odoo acrescenta os `default_<campo>` do contexto e os `ir.default` (que todo usuário interno grava
para si) DEPOIS das travas que olham o `vals` (`odoo/orm/models.py`, `_add_missing_default_values`
dentro do `create` base). Os roteiros do auditor de segurança (`auditoria_1610a_evidencias/e3/
reproduzir/aud_e1x`, `e3x_01`, `e3x_06`, `e3x_07`, `e3x_08`) copiados, sem depender do módulo dele:

* a marca "criado pela origem" e a origem do pedido pelo contexto (o E2-1 reaberto para quem só tem
  o grupo de assinatura) e pelo `ir.default`;
* a "prova final" (código de verificação, hash, selo) e o estado "assinado" pelo contexto;
* o signatário num pedido já enviado ou com evidência pelo contexto;
* a situação do certificado na empresa criada pelo contexto;
* guarda: a empresa do pedido pelo `default_company_id`.

Rodar: --test-tags gz_up_fe1
"""
import base64
import hashlib
from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from .test_e1_selo_por_empresa import CasoCincoEmpresas, gz_cnpj_teste, gz_pdf_teste


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fe1")
class TestE3bDefaultsDoCreate(HttpCase, CasoCincoEmpresas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        E = cls.empresas
        sign = "base.group_user,gz_sign.group_gz_sign_user"

        def usuario(login, grupos, empresas):
            return new_test_user(cls.env, login=login, groups=grupos, company_id=empresas[0].id,
                                 company_ids=[(6, 0, [e.id for e in empresas])])
        cls.sign_for = usuario("e3b_sign_for", sign, [E["FOR"]])
        cls.sign_contatos = usuario("e3b_sign_contatos", sign + ",base.group_partner_manager",
                                    [E["FOR"]])
        cls.gestor = usuario("e3b_gestor_empresas",
                             "base.group_user,base.group_erp_manager,base.group_partner_manager",
                             list(E.values()))
        cls.parceiro = cls.env["res.partner"].create({"name": "Origem E3b"})

    def setUp(self):
        super().setUp()
        self.chamadas = []
        Parceiro = type(self.env["res.partner"])

        def concluido(registro, pedido):
            self.chamadas.append((registro.id, pedido.id))
            return True
        remendo = patch.object(Parceiro, "_gz_sign_concluido", concluido, create=True)
        remendo.start()
        self.addCleanup(remendo.stop)

    # ── apoio ──────────────────────────────────────────────────────────
    def _rpc(self, model, method, args, kwargs=None):
        self.env.flush_all()
        try:
            return "ok", self.make_jsonrpc_request(
                "/web/dataset/call_kw/%s/%s" % (model, method),
                {"model": model, "method": method, "args": args, "kwargs": kwargs or {}})
        except JsonRpcException as erro:
            return "erro", str(erro)[:200]

    def _entrar(self, usuario):
        self.env.flush_all()
        self.authenticate(usuario.login, usuario.login)

    def _vals(self, **extra):
        vals = {"documento": base64.b64encode(gz_pdf_teste("Default E3b")).decode(),
                "documento_nome": "d.pdf", "assunto": "Default E3b",
                "company_id": self.empresas["FOR"].id,
                "signatario_ids": [[0, 0, {"nome": "Eu Mesmo", "email": "eu.e3b@example.com"}]]}
        vals.update(extra)
        return vals

    def _criar(self, contexto, **extra):
        return self._rpc("gz.sign.request", "create", [self._vals(**extra)], {"context": contexto})

    def _assinar(self, pid):
        pedido = self.env["gz.sign.request"].sudo().browse(pid)
        pedido.action_enviar()
        pedido.signatario_ids._gz_registrar_assinatura(aceite="Eu Mesmo")
        self.env.invalidate_all()
        return pedido

    def _pedidos(self):
        return self.env["gz.sign.request"].sudo().search([("assunto", "=", "Default E3b")])

    # ── E3-1 (a): a origem e a marca pelo contexto ─────────────────────
    def test_e3_1_origem_e_marca_pelo_default_do_contexto(self):
        origem = {"default_res_model": "res.partner", "default_res_id": self.parceiro.id}
        # quem só assina (sem escrita no contato): nem a origem, nem a marca
        self._entrar(self.sign_for)
        estado, _erro = self._criar(dict(origem, default_gz_pela_origem=True))
        self.assertEqual(estado, "erro", "pedido \"da origem\" criado pelo default_ do contexto")
        self.assertEqual(self._criar(origem)[0], "erro", "origem pelo default_ sem escrita nela")
        self.assertEqual(self._criar({"default_gz_pela_origem": True})[0], "erro")
        self.assertFalse(self._pedidos())
        # quem altera o contato: a origem pelo contexto vale como pelo vals — a marca, não
        self._entrar(self.sign_contatos)
        self.assertEqual(self._criar(dict(origem, default_gz_pela_origem=True))[0], "erro")
        estado, pid = self._criar(origem)
        self.assertEqual(estado, "ok", pid)
        self._assinar(pid)
        self.assertEqual(self.chamadas, [], "pedido avulso com a origem do contexto mexeu nela")

    def test_e3_1_marca_pelo_ir_default_do_usuario(self):
        """O `ir.default` do próprio usuário (qualquer interno grava o seu) também entra depois."""
        self._entrar(self.sign_contatos)
        estado, _r = self._rpc("ir.default", "set", ["gz.sign.request", "gz_pela_origem", True],
                               {"user_id": True})
        self.assertEqual(estado, "ok", _r)
        estado, _erro = self._criar({}, res_model="res.partner", res_id=self.parceiro.id)
        self.assertEqual(estado, "erro", "marca \"criado pela origem\" pelo ir.default")
        self.assertFalse(self._pedidos())

    # ── E3-1 / INFO-11: prova final e "assinado" pelo contexto ─────────
    def test_e3_1_prova_final_pelo_default_do_contexto(self):
        final = gz_pdf_teste("FINAL FABRICADO PELO DEFAULT")
        casos = {
            "assinado": {"default_state": "assinado"},
            "prova_final": {"default_documento_assinado": base64.b64encode(final).decode(),
                            "default_documento_assinado_hash": hashlib.sha256(final).hexdigest(),
                            "default_codigo_verificacao": "E3BDEFAULT01"},
            "selado": {"default_selado": True},
            "nome_final": {"default_documento_assinado_nome": "final.pdf"},
        }
        self._entrar(self.sign_for)
        for nome, contexto in casos.items():
            with self.subTest(caso=nome):
                self.assertEqual(self._criar(contexto)[0], "erro", "%s pelo default_" % nome)
        self.assertFalse(self._pedidos())
        self.logout()
        self.assertEqual(self.url_open("/gz/verificar/E3BDEFAULT01").status_code, 404)

    def test_e3_1_empresa_do_pedido_pelo_default_guarda(self):
        """Guarda (já recusado na e3): a empresa pelo `default_company_id` — agora conferida também
        no pedido criado."""
        self._entrar(self.sign_for)
        vals = self._vals()
        vals.pop("company_id")
        estado, _erro = self._rpc("gz.sign.request", "create", [vals], {"context": {
            "default_company_id": self.empresas["ICA"].id}})
        self.assertEqual(estado, "erro")
        self.assertFalse(self._pedidos())

    # ── o signatário pelo contexto ──────────────────────────────────────
    def test_e3_1_signatario_pelo_default_do_contexto(self):
        self._entrar(self.sign_for)
        _st, enviado = self._criar({})
        self.assertEqual(self._rpc("gz.sign.request", "action_enviar", [[enviado]])[0], "ok")
        _st, rascunho = self._criar({})
        novo = {"nome": "Parte forjada", "email": "forjada.e3b@example.com"}
        self.assertEqual(self._rpc("gz.sign.signer", "create", [dict(novo, request_id=enviado)])[0],
                         "erro", "guarda: pelo vals já era recusado")
        self.assertEqual(self._rpc("gz.sign.signer", "create", [novo], {"context": {
            "default_request_id": enviado}})[0], "erro", "signatário num pedido enviado pelo default_")
        for contexto in ({"default_state": "assinado"},
                         {"default_token_hash": hashlib.sha256(b"meu-token").hexdigest()},
                         {"default_data_assinatura": "2026-10-19 10:00:00"}):
            with self.subTest(contexto=list(contexto)):
                self.assertEqual(self._rpc("gz.sign.signer", "create", [dict(
                    novo, request_id=rascunho)], {"context": contexto})[0], "erro")
        Signatario = self.env["gz.sign.signer"].sudo()
        self.assertFalse(Signatario.search([("nome", "=", "Parte forjada")]))
        # guarda: o signatário comum num rascunho
        self.assertEqual(self._rpc("gz.sign.signer", "create", [dict(novo, request_id=rascunho)])[0],
                         "ok")

    # ── a situação do certificado pelo contexto ─────────────────────────
    def test_e3_1_situacao_do_certificado_pelo_default_do_contexto(self):
        cnpj = gz_cnpj_teste("63111222", "0001")
        self._entrar(self.gestor)
        for contexto in ({"default_gz_cert_estado": "valido"},
                         {"default_gz_cert_cnpj": "".join(c for c in cnpj if c.isdigit())},
                         {"default_gz_cert_titular": "TITULAR FORJADO:%s" % cnpj},
                         {"default_gz_cert_validade": "2030-01-01 00:00:00"}):
            with self.subTest(contexto=list(contexto)):
                estado, _erro = self._rpc("res.company", "create", [{
                    "name": "E3b NOVA %s" % list(contexto)[0], "vat": cnpj}], {"context": contexto})
                self.assertEqual(estado, "erro", "situação do certificado pelo default_")
        self.assertFalse(self.env["res.company"].sudo().search([("name", "like", "E3b NOVA")]))
        # guarda: o gestor de empresas cria a empresa sem certificado
        estado, criada = self._rpc("res.company", "create", [{"name": "E3b GUARDA", "vat": cnpj}])
        self.assertEqual(estado, "ok", criada)
