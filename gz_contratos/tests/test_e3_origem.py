# -*- coding: utf-8 -*-
"""FE3 (19/10/2026, entrega 1910a): o pedido avulso não mexe no contrato (E2-1) e o contrato só vai
para uma empresa de quem grava (E2-3).

O roteiro do auditor de segurança (`auditoria_1610a_evidencias/e2/reproduzir/aud_e1x`, `e2x_02` a e
b, `t_09` f) copiado, sem depender do módulo dele:

* (a) um usuário só da FOR, só com o grupo de assinatura, cria pelo RPC um pedido avulso que aponta
  para o termo da ICA em assinatura, assina pelo link — e o contrato da ICA ficava "assinado",
  com o pedido verdadeiro pendente;
* (b) o mesmo, apontando para um termo da FOR, e cancela o pedido — o contrato perdia o pedido
  verdadeiro (voltava a "gerado", sem pedido) e o pedido verdadeiro ficava órfão, "enviado";
* (f) um usuário de Contratos só da FOR levava um contrato da FOR para a ICA (regressão da FE2: a
  regravação interna em `sudo` não caía mais na regra de empresa).

Rodar: --test-tags gz_up_fe1
"""
import base64
from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_sign.tests.test_e1_selo_por_empresa import CasoCincoEmpresas, gz_pdf_teste

CPF = "529.982.247-25"


@tagged("post_install", "-at_install", "gz_contratos", "gz_up_fe1")
class TestE3OrigemDoContrato(HttpCase, CasoCincoEmpresas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        E = cls.empresas
        sign = "base.group_user,gz_sign.group_gz_sign_user"
        contr = "base.group_user,gz_contratos.group_gz_contrato_user,gz_sign.group_gz_sign_user"

        def usuario(login, grupos, empresas):
            return new_test_user(cls.env, login=login, groups=grupos, company_id=empresas[0].id,
                                 company_ids=[(6, 0, [e.id for e in empresas])])
        cls.sign_for = usuario("e3_sign_for", sign, [E["FOR"]])
        cls.contr = usuario("e3_contr", contr, [E["FOR"], E["ICA"]])
        cls.contr_for = usuario("e3_contr_for", contr, [E["FOR"]])
        cls.termo = cls.env["gz.contrato.tipo"].create(
            {"name": "Termo E3", "codigo": "TE3", "empresa_assina": False})
        modelo = cls.env["gz.contrato.modelo"].create({"name": "Termo E3", "tipo_id": cls.termo.id})
        versao = cls.env["gz.contrato.modelo.versao"].create(
            {"modelo_id": modelo.id, "corpo": "<p>Termo de {{ contratante.nome }} com "
                                              "{{ empresa.razao_social }}.</p>"})
        versao.action_publicar()
        cls.termo.modelo_id = modelo
        cls.ctx = {"context": {"allowed_company_ids": [E["FOR"].id, E["ICA"].id]}}

    def setUp(self):
        super().setUp()
        Relatorio = type(self.env["ir.actions.report"])

        def falso(rel, report_ref, res_ids=None, data=None):
            contrato = rel.env["gz.contrato"].sudo().browse((res_ids or [])[:1])
            return gz_pdf_teste("Contrato %s da empresa %s" % (
                contrato.name, contrato.company_id.name)), "pdf"
        trava = patch.object(Relatorio, "_render_qweb_pdf", falso)
        trava.start()
        self.addCleanup(trava.stop)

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

    def _contrato(self, empresa):
        return self.env["gz.contrato"].create({
            "tipo_id": self.termo.id, "company_id": empresa.id,
            "parte_ids": [(0, 0, {"papel": "contratante", "nome": "Maria E3",
                                  "documento": CPF, "email": "maria.e3@example.com"})]})

    def _em_assinatura(self, empresa):
        contrato = self._contrato(empresa)
        contrato.action_gerar_documento()
        contrato.action_criar_pedido_assinatura()
        contrato.request_id.action_enviar()
        return contrato

    def _forjar(self, contrato, empresa, kwargs=None):
        return self._rpc("gz.sign.request", "create", [{
            "documento": base64.b64encode(gz_pdf_teste("ORIGEM FORJADA")).decode(),
            "documento_nome": "f.pdf", "assunto": "Forjado", "company_id": empresa.id,
            "res_model": "gz.contrato", "res_id": contrato.id,
            "signatario_ids": [[0, 0, {"nome": "Eu Mesmo", "email": "eu.e3@example.com"}]]}],
            kwargs)

    def _assinar(self, pid):
        pedido = self.env["gz.sign.request"].sudo().browse(pid)
        if pedido.state == "rascunho":
            pedido.action_enviar()
        for signatario in pedido.signatario_ids.filtered(lambda s: s.state != "assinado"):
            signatario._gz_registrar_assinatura(aceite=signatario.nome)
        self.env.invalidate_all()
        return pedido

    # ── E2-1 (a): o pedido forjado não assina o termo de outra empresa ──
    def test_e2_1_a_pedido_forjado_nao_assina_o_termo_da_ica(self):
        E = self.empresas
        c_ica = self._em_assinatura(E["ICA"])
        real = c_ica.request_id
        self._entrar(self.sign_for)
        estado, _erro = self._forjar(c_ica, E["FOR"])
        self.assertEqual(estado, "erro", "usuário só da FOR apontou um pedido para o termo da ICA")
        # quem pode alterar o contrato da ICA cria o pedido avulso — e ele não conclui o contrato
        self._entrar(self.contr)
        estado, pid = self._forjar(c_ica, E["ICA"], self.ctx)
        self.assertEqual(estado, "ok", pid)
        self.assertEqual(self._assinar(pid).state, "assinado")
        self.assertEqual((c_ica.estado, c_ica.request_id), ("em_assinatura", real),
                         "contrato concluído por um pedido que não é o dele")
        self.assertFalse(c_ica.data_assinatura)
        # guarda: o pedido verdadeiro conclui
        self._assinar(real.id)
        self.assertEqual(c_ica.estado, "assinado")

    # ── E2-1 (b): o pedido forjado cancelado não solta o contrato ───────
    def test_e2_1_b_pedido_forjado_cancelado_nao_solta_o_contrato(self):
        E = self.empresas
        c_for = self._em_assinatura(E["FOR"])
        real = c_for.request_id
        self._entrar(self.sign_for)
        self.assertEqual(self._forjar(c_for, E["FOR"])[0], "erro")
        self._entrar(self.contr)
        estado, pid = self._forjar(c_for, E["FOR"], self.ctx)
        self.assertEqual(estado, "ok", pid)
        self.assertEqual(self._rpc("gz.sign.request", "action_cancelar", [[pid]], self.ctx)[0], "ok")
        recusado_id = self._forjar(c_for, E["FOR"], self.ctx)[1]
        recusado = self.env["gz.sign.request"].sudo().browse(recusado_id)
        recusado.action_enviar()
        recusado.signatario_ids._gz_registrar_recusa("não quero", ip="203.0.113.7")
        self.env.invalidate_all()
        self.assertEqual((c_for.estado, c_for.request_id, real.state),
                         ("em_assinatura", real, "enviado"),
                         "o pedido verdadeiro foi desligado por um pedido forjado")
        # guarda: cancelar o pedido verdadeiro solta o contrato, como sempre
        real.action_cancelar()
        self.assertEqual((c_for.estado, c_for.request_id.id), ("gerado", False))

    def test_e2_1_ganchos_so_do_pedido_do_contrato(self):
        """Os ganchos do contrato ignoram o pedido que não é o `request_id` dele (o antigo,
        substituído, ou um chamado direto)."""
        E = self.empresas
        contrato = self._em_assinatura(E["FOR"])
        real = contrato.request_id
        outro = self._em_assinatura(E["FOR"]).request_id
        for gancho in ("_gz_sign_concluido", "_gz_sign_recusado", "_gz_sign_cancelado",
                       "_gz_sign_vencido"):
            getattr(contrato, gancho)(outro)
        self.assertEqual((contrato.estado, contrato.request_id), ("em_assinatura", real))
        self.assertFalse(contrato.activity_ids, "aviso de vencido de outro pedido")
        contrato._gz_sign_concluido(real)
        self.assertEqual(contrato.estado, "assinado")

    # ── E2-3: o contrato só vai para uma empresa de quem grava ──────────
    def test_e2_3_contrato_nao_vai_para_empresa_alheia(self):
        E = self.empresas
        c = self._contrato(E["FOR"])
        c.action_gerar_documento()
        self._entrar(self.contr_for)
        estado, _erro = self._rpc("gz.contrato", "write", [[c.id], {"company_id": E["ICA"].id}])
        self.env.invalidate_all()
        self.assertEqual((estado, c.company_id), ("erro", E["FOR"]),
                         "usuário só da FOR levou o contrato para a ICA")
        # guarda: quem é das duas leva (o PDF deixa de valer, como antes)
        self._entrar(self.contr)
        self.assertEqual(self._rpc("gz.contrato", "write", [[c.id], {"company_id": E["ICA"].id}],
                                   self.ctx)[0], "ok")
        self.env.invalidate_all()
        self.assertEqual((c.company_id, c.estado), (E["ICA"], "rascunho"))
