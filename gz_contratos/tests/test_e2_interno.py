# -*- coding: utf-8 -*-
"""FE2 (19/10/2026, entrega 1910a): nenhum contexto vindo do cliente desliga trava (E1-3).

O caso do auditor de segurança (`aud_e1x`, `t_09` c, d, e) copiado: com `gz_contrato_interno` no
contexto do RPC, um usuário de Contratos levava um contrato EM ASSINATURA para outra empresa, mudava
a empresa de um contrato gerado SEM invalidar o PDF (texto da FOR selado com o e-CNPJ da ICA) e
gravava "assinado" com um PDF fabricado. E a varredura dos outros contextos "internos" do
`gz_contratos` e do `gz_sign`: `gz_publicando` (versão publicada reescrita) e
`gz_cancelado_pela_origem` (pedido cancelado sem avisar o contrato). Mais a tela (E1-M1): empresas
sem telefone nem e-mail ao lado do aviso de certificado.

Rodar: --test-tags gz_up_fe1
"""
import base64
from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_sign.tests.test_e1_selo_por_empresa import CasoCincoEmpresas, gz_pdf_teste

CPF = "529.982.247-25"


@tagged("post_install", "-at_install", "gz_contratos", "gz_up_fe1")
class TestE2Interno(HttpCase, CasoCincoEmpresas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        E = cls.empresas
        grupos = "base.group_user,gz_contratos.group_gz_contrato_user,gz_sign.group_gz_sign_user"
        cls.contr = new_test_user(cls.env, login="e2_contr", groups=grupos,
                                  company_id=E["FOR"].id,
                                  company_ids=[(6, 0, [E["FOR"].id, E["ICA"].id])])
        cls.gerente = new_test_user(
            cls.env, login="e2_gerente_contr",
            groups="base.group_user,gz_contratos.group_gz_contrato_manager",
            company_id=E["FOR"].id, company_ids=[(6, 0, [E["FOR"].id])])
        cls.termo = cls.env["gz.contrato.tipo"].create(
            {"name": "Termo E2", "codigo": "TE2", "empresa_assina": False})
        modelo = cls.env["gz.contrato.modelo"].create({"name": "Termo E2", "tipo_id": cls.termo.id})
        cls.versao = cls.env["gz.contrato.modelo.versao"].create(
            {"modelo_id": modelo.id, "corpo": "<p>Termo de {{ contratante.nome }} com "
                                              "{{ empresa.razao_social }}.</p>"})
        cls.versao.action_publicar()
        cls.termo.modelo_id = modelo
        cls.ctx = {"allowed_company_ids": [E["FOR"].id, E["ICA"].id]}

    def setUp(self):
        super().setUp()
        # Em teste o Odoo devolve HTML no lugar do PDF: um PDF de verdade que diz de que empresa é
        # o texto do contrato (o mesmo recurso do auditor).
        Relatorio = type(self.env["ir.actions.report"])

        def falso(rel, report_ref, res_ids=None, data=None):
            contrato = rel.env["gz.contrato"].sudo().browse((res_ids or [])[:1])
            return gz_pdf_teste("Contrato %s texto da empresa %s" % (
                contrato.name, contrato.company_id.name)), "pdf"
        trava = patch.object(Relatorio, "_render_qweb_pdf", falso)
        trava.start()
        self.addCleanup(trava.stop)

    def _rpc(self, model, method, args, kwargs=None, botao=False):
        self.env.flush_all()
        rota = "/web/dataset/call_button" if botao else "/web/dataset/call_kw"
        try:
            return "ok", self.make_jsonrpc_request(
                "%s/%s/%s" % (rota, model, method),
                {"model": model, "method": method, "args": args, "kwargs": kwargs or {}})
        except JsonRpcException as erro:
            return "erro", str(erro)[:200]

    def _entrar(self, usuario):
        self.env.flush_all()
        self.authenticate(usuario.login, usuario.login)

    def _contrato(self, empresa):
        return self.env["gz.contrato"].create({
            "tipo_id": self.termo.id, "company_id": empresa.id,
            "parte_ids": [(0, 0, {"papel": "contratante", "nome": "Maria E2",
                                  "documento": CPF, "email": "maria.e2@example.com"})]})

    # ── E1-3 ────────────────────────────────────────────────────────────
    def test_e1_3_contexto_interno_do_rpc_nao_libera_nada(self):
        E = self.empresas
        forjado = {"context": dict(self.ctx, gz_contrato_interno=True)}
        # (c) em assinatura → outra empresa
        c = self._contrato(E["FOR"])
        c.action_gerar_documento()
        c.action_criar_pedido_assinatura()
        c.request_id.action_enviar()
        self._entrar(self.contr)
        self.assertEqual(self._rpc("gz.contrato", "write", [[c.id], {"company_id": E["ICA"].id}],
                                   forjado)[0], "erro", "contexto do fluxo aceito do RPC")
        self.env.invalidate_all()
        self.assertEqual((c.estado, c.company_id), ("em_assinatura", E["FOR"]))
        # (d) gerado com o texto da FOR → ICA: o PDF deixa de valer; o pedido sai com o texto da ICA
        d = self._contrato(E["FOR"])
        d.action_gerar_documento()
        self.assertEqual(self._rpc("gz.contrato", "write", [[d.id], {"company_id": E["ICA"].id}],
                                   forjado)[0], "ok")
        self.env.invalidate_all()
        self.assertEqual((d.estado, bool(d.pdf)), ("rascunho", False),
                         "trocar a empresa invalida o PDF (texto da FOR)")
        self.assertEqual(self._rpc("gz.contrato", "action_criar_pedido_assinatura", [[d.id]],
                                   {"context": self.ctx}, botao=True)[0], "ok")
        self.env.invalidate_all()
        pedido = d.request_id.sudo()
        self.assertEqual(pedido.company_id, E["ICA"])
        self.assertIn(b"texto da empresa E1 ICA", base64.b64decode(pedido.documento))
        # (e) "assinado" com um PDF fabricado
        e = self._contrato(E["FOR"])
        fabricado = base64.b64encode(gz_pdf_teste("CONTRATO FABRICADO")).decode()
        self.assertEqual(self._rpc("gz.contrato", "write", [[e.id], {
            "estado": "assinado", "pdf": fabricado}], forjado)[0], "erro",
            "contrato 'assinado' fabricado pelo RPC")
        self.env.invalidate_all()
        self.assertEqual((e.estado, bool(e.pdf)), ("rascunho", False))

    def test_publicando_vindo_do_rpc_nao_reescreve_versao_publicada(self):
        self._entrar(self.gerente)
        resultado = self._rpc("gz.contrato.modelo.versao", "write", [[self.versao.id], {
            "corpo": "<p>TEXTO TROCADO DEPOIS DE PUBLICADO</p>"}],
            {"context": {"gz_publicando": True}})
        self.assertEqual(resultado[0], "erro")
        self.env.invalidate_all()
        self.assertNotIn("TROCADO", str(self.versao.corpo))
        # guarda: o gerente publica e cria versão nova pelos botões
        estado, nova = self._rpc("gz.contrato.modelo.versao", "action_nova_versao",
                                 [[self.versao.id]], botao=True)
        self.assertEqual(estado, "ok", nova)
        nova = self.env["gz.contrato.modelo.versao"].browse(nova["res_id"])
        self.assertEqual(self._rpc("gz.contrato.modelo.versao", "action_publicar", [[nova.id]],
                                   botao=True)[0], "ok")
        self.env.invalidate_all()
        self.assertEqual(nova.estado, "publicada")

    def test_cancelado_pela_origem_vindo_do_rpc_avisa_o_contrato(self):
        E = self.empresas
        c = self._contrato(E["FOR"])
        c.action_gerar_documento()
        c.action_criar_pedido_assinatura()
        c.request_id.action_enviar()
        pedido = c.request_id
        self._entrar(self.contr)
        resultado = self._rpc("gz.sign.request", "action_cancelar", [[pedido.id]],
                              {"context": {"gz_cancelado_pela_origem": True}}, botao=True)
        self.assertEqual(resultado[0], "ok", resultado)
        self.env.invalidate_all()
        self.assertEqual(pedido.state, "cancelado")
        self.assertEqual((c.estado, c.request_id), ("gerado", self.env["gz.sign.request"]),
                         "o contrato soube do cancelamento")
        # guarda: cancelar o CONTRATO cancela o pedido dele, e o contrato termina "cancelado"
        c2 = self._contrato(E["FOR"])
        c2.action_gerar_documento()
        c2.action_criar_pedido_assinatura()
        c2.request_id.action_enviar()
        self.assertEqual(self._rpc("gz.contrato", "action_cancelar", [[c2.id]], botao=True)[0], "ok")
        self.env.invalidate_all()
        self.assertEqual((c2.estado, c2.request_id.state), ("cancelado", "cancelado"))

    # ── E1-M1: a tela ───────────────────────────────────────────────────
    def test_definicoes_mostram_empresa_sem_telefone_nem_email(self):
        self.empresas["GPR"].write({"phone": False, "email": False})
        config = self.env["res.config.settings"].create({})
        self.assertIn("Sem telefone nem e-mail no cadastro:", config.gz_contratos_sem_canal)
        self.assertIn("E1 GPR", config.gz_contratos_sem_canal)
        self.assertNotIn("E1 FOR", config.gz_contratos_sem_canal)
