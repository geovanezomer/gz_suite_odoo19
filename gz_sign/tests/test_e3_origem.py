# -*- coding: utf-8 -*-
"""FE3 (19/10/2026, entrega 1910a): reauditoria da tag `e2` no `gz_sign`.

* **E2-1 (ALTO)** — `res_model`/`res_id` do pedido eram `readonly` só na tela, o `create` não
  conferia a origem e `_gz_avisar_origem` chamava o gancho de QUALQUER pedido que apontasse para
  ela: um pedido avulso criado pelo RPC por um usuário só da FOR concluía o termo da ICA, o aceite
  de um convênio da MFU, e, cancelado, desligava o pedido verdadeiro de um contrato. Agora:
  apontar um pedido para um documento fora do `sudo` exige poder ALTERAR o documento; a marca
  "criado pela origem" (`gz_pela_origem`) é só do servidor; e a origem só recebe o efeito (e só
  entrega o link / muda o WhatsApp) do pedido que é DELA — o que ela aponta (`request_id`) ou o que
  nasceu do fluxo dela. Aqui com uma origem genérica (`res.partner`, ganchos por
  `patch.object(..., create=True)`); o contrato está em `gz_contratos/tests/test_e3_origem.py` e o
  vínculo do convênio em `gz_contratos_clinica/tests/test_e3_filial_e_origem.py`.
* **Ce2-B1/B2/B3** — a situação "inválido" não diz mais "Senha ou arquivo inválido" para o
  certificado de outra empresa / e-CPF; a conferência diz "senha errada" quando o arquivo nem abriu;
  `_compute_gz_cert_valido` depende também do CNPJ lido e do CNPJ do cadastro (`@api.depends`
  duplicado: o de cima vencia).

Rodar: --test-tags gz_up_fe1
"""
import base64

from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from .test_e1_selo_por_empresa import CasoCincoEmpresas, gz_pdf_teste
from .test_e2_auditorias import _migracao_gz_sign, pfx_livre


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fe1")
class TestE3OrigemDoPedido(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        icp = cls.env["ir.config_parameter"].sudo()
        for chave, valor in (("codigo_exigir", False), ("link_email", "True"),
                             ("link_whatsapp", False), ("copia_conclusao", False)):
            icp.set_param("gz_sign." + chave, valor)
        sign = "base.group_user,gz_sign.group_gz_sign_user"
        cls.sign = new_test_user(cls.env, login="e3_sign", groups=sign)
        cls.sign_contatos = new_test_user(cls.env, login="e3_sign_contatos",
                                          groups=sign + ",base.group_partner_manager")
        cls.parceiro = cls.env["res.partner"].create({"name": "Origem E3"})
        cls.outro = cls.env["res.partner"].create({"name": "Outra origem E3"})

    def setUp(self):
        super().setUp()
        self.chamadas = []
        Parceiro = type(self.env["res.partner"])

        def gancho(nome):
            def chamado(registro, pedido):
                self.chamadas.append((nome, registro.id, pedido.id))
                return True
            return chamado
        for nome in ("_gz_sign_concluido", "_gz_sign_cancelado", "_gz_sign_recusado"):
            remendo = patch.object(Parceiro, nome, gancho(nome), create=True)
            remendo.start()
            self.addCleanup(remendo.stop)
        for nome, valor in (
                ("_gz_sign_signatarios", lambda r: [{"nome": "Ana E3", "email": "ana.e3@example.com"}]),
                ("_gz_sign_documento", lambda r: (gz_pdf_teste("Documento E3"), "e3.pdf"))):
            remendo = patch.object(Parceiro, nome, valor, create=True)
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
        vals = {"documento": base64.b64encode(gz_pdf_teste("Forjado E3")).decode(),
                "documento_nome": "f.pdf", "assunto": "Forjado E3",
                "signatario_ids": [[0, 0, {"nome": "Eu Mesmo", "email": "eu.e3@example.com"}]]}
        vals.update(extra)
        return vals

    def _assinar(self, pedido):
        pedido = pedido.sudo()
        if pedido.state == "rascunho":
            pedido.action_enviar()
        for signatario in pedido.signatario_ids.filtered(lambda s: s.state != "assinado"):
            signatario._gz_registrar_assinatura(aceite=signatario.nome)
        self.env.invalidate_all()
        return pedido

    def _efeitos(self, nome=None):
        return [c for c in self.chamadas if nome is None or c[0] == nome]

    # ── E2-1: apontar para um documento exige poder alterá-lo ───────────
    def test_e2_1_apontar_para_documento_exige_escrita_nele(self):
        Pedido = self.env["gz.sign.request"].sudo()
        origem = {"res_model": "res.partner", "res_id": self.parceiro.id}
        # quem só assina (não altera contatos) não aponta um pedido para o contato
        self._entrar(self.sign)
        estado, erro = self._rpc("gz.sign.request", "create", [self._vals(**origem)])
        self.assertEqual(estado, "erro", "pedido avulso apontando para um documento que não é dele")
        estado, _erro = self._rpc("gz.sign.request", "create", [self._vals(
            res_model="gz.modelo.que.nao.existe", res_id=1)])
        self.assertEqual(estado, "erro", "origem inexistente")
        # o avulso de sempre (sem origem) continua
        estado, pid = self._rpc("gz.sign.request", "create", [self._vals()])
        self.assertEqual(estado, "ok", pid)
        estado, _erro = self._rpc("gz.sign.request", "write", [[pid], origem])
        self.assertEqual(estado, "erro", "nem depois, por gravação")
        self.assertFalse(Pedido.browse(pid).res_model)
        # quem pode alterar o contato aponta — mas a marca do servidor não vem do cliente
        self._entrar(self.sign_contatos)
        estado, pid = self._rpc("gz.sign.request", "create", [self._vals(**origem)])
        self.assertEqual(estado, "ok", pid)
        self.assertFalse(Pedido.browse(pid).gz_pela_origem, "apontar não faz o pedido ser da origem")
        for args in ([self._vals(gz_pela_origem=True, **origem)],):
            estado, _erro = self._rpc("gz.sign.request", "create", args)
            self.assertEqual(estado, "erro", "marca \"criado pela origem\" vinda do RPC")
        estado, _erro = self._rpc("gz.sign.request", "write", [[pid], {"gz_pela_origem": True}])
        self.assertEqual(estado, "erro")
        estado, _erro = self._rpc("gz.sign.request", "load", [
            [".id", "gz_pela_origem"], [[str(pid), "1"]]])
        self.assertFalse(Pedido.browse(pid).gz_pela_origem, "nem pela importação")

    # ── E2-1: só o pedido DA origem mexe nela ───────────────────────────
    def test_e2_1_pedido_avulso_nao_conclui_nem_cancela_a_origem(self):
        origem = {"res_model": "res.partner", "res_id": self.parceiro.id}
        self._entrar(self.sign_contatos)
        _st, assinado = self._rpc("gz.sign.request", "create", [self._vals(**origem)])
        _st, cancelado = self._rpc("gz.sign.request", "create", [self._vals(**origem)])
        Pedido = self.env["gz.sign.request"].sudo()
        forjado = self._assinar(Pedido.browse(assinado))
        estado, _erro = self._rpc("gz.sign.request", "action_cancelar", [[cancelado]])
        self.assertEqual(self._efeitos(), [], "pedido avulso concluiu/cancelou o documento de origem")
        self.assertEqual(forjado.state, "assinado", "o documento avulso se assina")
        self.assertEqual(estado, "ok")
        self.assertEqual(Pedido.browse(cancelado).state, "cancelado")
        self.assertIsNone(forjado._gz_origem_reconhecida())
        self.assertEqual(forjado._gz_origem(), self.parceiro, "a origem continua à vista")

    def test_e2_1_pedido_do_fluxo_da_origem_continua_mexendo(self):
        """Guarda: o pedido criado pelo fluxo da origem (`gz.sign.servico`, como o usuário) e o
        criado pelo servidor (`sudo`: espelho de ponto, assinatura nativa) são DELA."""
        servico = self.env["gz.sign.servico"].with_user(self.sign_contatos)
        pedido = servico.gz_preparar(self.parceiro.with_user(self.sign_contatos))
        self.assertEqual(pedido.create_uid, self.sign_contatos, "nasce como o usuário")
        self._assinar(pedido)
        self.assertEqual(self._efeitos("_gz_sign_concluido"),
                         [("_gz_sign_concluido", self.parceiro.id, pedido.id)])
        do_servidor = self.env["gz.sign.request"].create(self._vals(
            res_model="res.partner", res_id=self.outro.id))
        do_servidor.action_cancelar()          # create em `sudo` com origem: o servidor
        self.assertIn(("_gz_sign_cancelado", self.outro.id, do_servidor.id), self._efeitos())

    def test_e2_1_trocar_a_origem_tira_a_marca(self):
        servico = self.env["gz.sign.servico"].with_user(self.sign_contatos)
        pedido = servico.gz_preparar(self.parceiro.with_user(self.sign_contatos))
        copia = pedido.sudo().copy()          # como usuário, a cópia já é recusada (prova final)
        if not copia.signatario_ids:
            copia.sudo().write({"signatario_ids": [(0, 0, {"nome": "Ana E3",
                                                           "email": "ana.e3@example.com"})]})
        pedido.with_user(self.sign_contatos).write({"res_id": self.outro.id})
        self._assinar(pedido)
        self._assinar(copia)
        self.assertEqual(self._efeitos(), [], "cópia ou pedido reapontado mexeu na origem")
        self.assertFalse(copia.gz_pela_origem, "a cópia não é o pedido da origem")
        self.assertFalse(pedido.gz_pela_origem, "apontado para outro documento, deixa de ser dele")

    def test_e2_1_entrega_do_link_so_pela_origem_do_proprio_pedido(self):
        """A origem que entrega o link (`_gz_sign_entrega_propria`, o autoatendimento) não assume a
        entrega de um pedido avulso que só aponta para ela."""
        consultas = []

        def entrega(registro, pedido, signatarios, reenvio=False, lembrete=False):
            consultas.append(pedido.id)
            return True
        with patch.object(type(self.env["res.partner"]), "_gz_sign_entrega_propria", entrega,
                          create=True):
            avulso = self.env["gz.sign.request"].with_user(self.sign_contatos).create(
                self._vals(res_model="res.partner", res_id=self.parceiro.id))
            avulso.sudo().action_enviar()
            self.assertTrue(avulso.sudo().signatario_ids.token_hash, "o gz_sign entregou o link")
            self.assertEqual(consultas, [], "a origem assumiu a entrega de um pedido que não é dela")
            servico = self.env["gz.sign.servico"].with_user(self.sign_contatos)
            dela = servico.gz_preparar(self.parceiro.with_user(self.sign_contatos))
            dela.sudo().action_enviar()
            self.assertEqual(consultas, [dela.id])

    def test_e2_1_migracao_marca_os_pedidos_que_ja_existem(self):
        """Os pedidos de antes desta versão (aceite, consentimento, espelho de ponto em andamento)
        continuam avisando a origem: a migração os marca, e loga os em aberto para conferência."""
        antigo = self.env["gz.sign.request"].create(self._vals(
            res_model="res.partner", res_id=self.parceiro.id))
        avulso = self.env["gz.sign.request"].create(self._vals())
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_sign_request SET gz_pela_origem = NULL WHERE id IN %s",
                            ((antigo.id, avulso.id),))
        self.env.invalidate_all()
        self.assertFalse(antigo.gz_pela_origem)
        with self.assertLogs("gz_sign_mig_19_0_6_14_0", "WARNING") as logs:
            _migracao_gz_sign()._marcar_pedidos_da_origem(self.env)
        self.env.invalidate_all()
        self.assertTrue(antigo.gz_pela_origem)
        self.assertFalse(avulso.gz_pela_origem, "pedido sem origem continua avulso")
        self.assertTrue([l for l in logs.output if antigo.name in l and "res.partner" in l], logs.output)
        self._assinar(antigo)
        self.assertEqual(self._efeitos("_gz_sign_concluido"),
                         [("_gz_sign_concluido", self.parceiro.id, antigo.id)])


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fe1")
class TestE3SituacaoDoCertificado(CasoCincoEmpresas):

    def test_ce2_b1_rotulo_da_situacao_invalida(self):
        rotulos = dict(self.env["res.company"]._fields["gz_cert_estado"].selection)
        self.assertEqual(rotulos["invalido"], "Inválido",
                         "o certificado de outra empresa/e-CPF não é \"senha ou arquivo inválido\"")
        mfu = self.empresas["MFU"]
        mfu.sudo().write({"gz_cert_arquivo": base64.b64encode(self.pfx["FOR"]),
                          "gz_cert_senha": "senha-FOR"})
        mfu.action_gz_validar_certificado()
        self.assertEqual(mfu.gz_cert_estado, "invalido")
        self.assertIn("não de", mfu.gz_cert_mensagem, "a mensagem diz de quem é o certificado")

    def test_ce2_b2_conferencia_diz_senha_errada(self):
        gpr = self.empresas["GPR"]
        gpr.sudo().write({"gz_cert_senha": "senha-trocada"})
        gpr.action_gz_validar_certificado()
        self.assertEqual(gpr.gz_cert_estado, "invalido")
        self.assertIn("senha errada", gpr.gz_cert_conferencia)
        self.assertNotIn("sem CNPJ", gpr.gz_cert_conferencia)
        # guarda: o certificado que abre e não traz CNPJ continua "sem CNPJ reconhecível"
        ica = self.empresas["ICA"]
        ica.sudo().write({"gz_cert_arquivo": base64.b64encode(pfx_livre("SEM CNPJ E3", "x")),
                          "gz_cert_senha": "x"})
        ica.action_gz_validar_certificado()
        self.assertEqual(ica.gz_cert_conferencia, "certificado sem CNPJ reconhecível")

    def test_ce2_b3_sela_depende_do_cnpj(self):
        metodo = type(self.env["res.company"])._compute_gz_cert_valido
        self.assertLessEqual({"gz_cert_estado", "gz_cert_validade", "gz_cert_cnpj", "vat"},
                             set(metodo._depends))
        empresa = self.empresas["FOR"]
        self.assertTrue(empresa.gz_cert_valido)
        # mudar o CNPJ do cadastro recalcula "Sela os documentos" na mesma transação
        empresa.partner_id.vat = self.empresas["MFU"].vat
        self.assertFalse(empresa.gz_cert_valido)
