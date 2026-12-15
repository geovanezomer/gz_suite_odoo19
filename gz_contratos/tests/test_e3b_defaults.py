# -*- coding: utf-8 -*-
"""FE3b (19/10/2026, entrega 1910a): o contrato CRIADO é conferido, não só o `vals` (E3-1).

O caso do auditor (`aud_e1x`, `e3x_06` e `e3x_08`): por RPC, com o `default_<campo>` do contexto,
um usuário de Contratos criava um rascunho com o PDF (`default_pdf`) e o pedido de assinatura
(`default_request_id`) escolhidos por ele; o `default_estado="assinado"` só caía por acaso, na
gravação das partes padrão. E a empresa do contrato pelo `default_company_id` (guarda).

Rodar: --test-tags gz_up_fe1
"""
import base64

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_sign.tests.test_e1_selo_por_empresa import CasoCincoEmpresas, gz_pdf_teste

CPF = "529.982.247-25"


@tagged("post_install", "-at_install", "gz_contratos", "gz_up_fe1")
class TestE3bContratoCriado(HttpCase, CasoCincoEmpresas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        E = cls.empresas
        cls.contr_for = new_test_user(
            cls.env, login="e3b_contr_for",
            groups="base.group_user,gz_contratos.group_gz_contrato_user,gz_sign.group_gz_sign_user",
            company_id=E["FOR"].id, company_ids=[(6, 0, [E["FOR"].id])])
        cls.termo = cls.env["gz.contrato.tipo"].create(
            {"name": "Termo E3b", "codigo": "TE3B", "empresa_assina": False})
        modelo = cls.env["gz.contrato.modelo"].create({"name": "Termo E3b", "tipo_id": cls.termo.id})
        versao = cls.env["gz.contrato.modelo.versao"].create(
            {"modelo_id": modelo.id, "corpo": "<p>Termo de {{ contratante.nome }}.</p>"})
        versao.action_publicar()
        cls.termo.modelo_id = modelo

    def _rpc(self, model, method, args, kwargs=None):
        self.env.flush_all()
        try:
            return "ok", self.make_jsonrpc_request(
                "/web/dataset/call_kw/%s/%s" % (model, method),
                {"model": model, "method": method, "args": args, "kwargs": kwargs or {}})
        except JsonRpcException as erro:
            return "erro", str(erro)[:200]

    def _vals(self, **extra):
        vals = {"tipo_id": self.termo.id, "company_id": self.empresas["FOR"].id,
                "parte_ids": [[0, 0, {"papel": "contratante", "nome": "Maria E3b",
                                      "documento": CPF, "email": "maria.e3b@example.com"}]]}
        vals.update(extra)
        return vals

    def test_e3_1_fluxo_do_contrato_pelo_default_do_contexto(self):
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(gz_pdf_teste("Pedido alheio E3b")),
            "documento_nome": "p.pdf", "assunto": "Pedido alheio", "company_id": self.empresas["FOR"].id,
            "signatario_ids": [(0, 0, {"nome": "Alguém", "email": "alguem.e3b@example.com"})]})
        pdf = base64.b64encode(gz_pdf_teste("PDF ESCOLHIDO PELO DEFAULT")).decode()
        casos = {
            "pdf": {"default_pdf": pdf},
            "pedido": {"default_request_id": pedido.id},
            "estado": {"default_estado": "assinado"},
            "data": {"default_data_assinatura": "2026-10-19 10:00:00"},
            "texto": {"default_corpo_renderizado": "<p>TEXTO ESCOLHIDO</p>"},
            "efeito": {"default_efeito_estado": "executado"},
        }
        self.authenticate(self.contr_for.login, self.contr_for.login)
        for nome, contexto in casos.items():
            with self.subTest(caso=nome):
                estado, _erro = self._rpc("gz.contrato", "create", [self._vals()],
                                          {"context": contexto})
                self.assertEqual(estado, "erro", "%s do contrato pelo default_" % nome)
        Contrato = self.env["gz.contrato"].sudo()
        self.assertFalse(Contrato.search([("tipo_id", "=", self.termo.id)]))
        # guarda: o rascunho comum nasce
        self.assertEqual(self._rpc("gz.contrato", "create", [self._vals()])[0], "ok")
        self.assertEqual(Contrato.search([("tipo_id", "=", self.termo.id)]).estado, "rascunho")

    def test_e3_1_empresa_do_contrato_pelo_default_guarda(self):
        self.authenticate(self.contr_for.login, self.contr_for.login)
        vals = self._vals()
        vals.pop("company_id")
        estado, _erro = self._rpc("gz.contrato", "create", [vals], {"context": {
            "default_company_id": self.empresas["ICA"].id}})
        self.assertEqual(estado, "erro", "contrato na ICA por quem é só da FOR")
        self.assertFalse(self.env["gz.contrato"].sudo().search([("tipo_id", "=", self.termo.id)]))
