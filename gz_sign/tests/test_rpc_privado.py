# -*- coding: utf-8 -*-
"""RPC do gz_sign (varredura da auditoria de 16/10/2026; decisao_a4 §0-2 e §1 AC3).

No Odoo 19 o `call_kw` (`odoo/service/model.py`, `get_public_method`) barra só método privado
(`_nome` ou `@api.private`) e NÃO confere acesso aos ids. Método público que faz `sudo` era,
portanto, uma porta para qualquer usuário logado — até o portal. A regra:

- não é botão nem é chamado por JS → `@api.private` (o Python continua chamando igual);
- botão → conferência (`check_access`/grupo) ANTES do `sudo`.

Cada método é chamado de verdade, por `/web/dataset/call_kw` ou `/web/dataset/call_button`,
como portal e como usuário interno sem grupo nenhum do módulo.
"""
import base64

from odoo.tests import HttpCase, new_test_user, tagged

PRIVADO = "cannot be called remotely"
ACESSO = "odoo.exceptions.AccessError"


class RpcCaso(HttpCase):
    """Auxiliares de RPC (também usados pelos testes de gz_contratos e gz_contratos_clinica)."""

    def _entrar(self, usuario):
        self.env.flush_all()
        self.authenticate(usuario.login, usuario.login)

    def _rpc(self, modelo, metodo, args, kwargs=None, botao=False):
        rota = "/web/dataset/call_button" if botao else "/web/dataset/call_kw"
        resposta = self.opener.post("%s%s/%s.%s" % (self.base_url(), rota, modelo, metodo), json={
            "id": 0, "jsonrpc": "2.0", "method": "call",
            "params": {"model": modelo, "method": metodo, "args": args,
                       "kwargs": kwargs or {}}})
        resposta.raise_for_status()
        dados = resposta.json()
        return dados.get("result"), (dados.get("error") or {}).get("data")

    def _privado(self, quem, modelo, metodo, args, kwargs=None):
        resultado, erro = self._rpc(modelo, metodo, args, kwargs)
        self.assertTrue(erro, "%s chamou %s.%s por RPC e recebeu: %r"
                        % (quem, modelo, metodo, resultado))
        self.assertEqual(erro["name"], ACESSO, "%s.%s: %s" % (modelo, metodo, erro.get("message")))
        self.assertIn(PRIVADO, erro["message"],
                      "%s.%s tem de ser privado para o RPC (barrado por %s: %s)"
                      % (modelo, metodo, quem, erro["message"]))

    def _colher(self, falhas, conferir, *args, **kwargs):
        """Roda uma conferência e guarda a falha, para o teste falhar UMA vez no fim, com a lista
        inteira (a falha só em `subTest` não aparece como falha do teste no resumo da rodada)."""
        try:
            conferir(*args, **kwargs)
        except AssertionError as erro:
            falhas.append(str(erro).split("\n")[0][:400])

    def _sem_falhas(self, falhas, oque):
        if falhas:
            self.fail("%s (%d):\n  %s" % (oque, len(falhas), "\n  ".join(falhas)))

    def _barrado(self, quem, modelo, metodo, args, kwargs=None, botao=True):
        resultado, erro = self._rpc(modelo, metodo, args, kwargs, botao=botao)
        self.assertTrue(erro, "%s apertou %s.%s por RPC e recebeu: %r"
                        % (quem, modelo, metodo, resultado))
        self.assertEqual(erro["name"], ACESSO, "%s → %s.%s: %s"
                         % (quem, modelo, metodo, erro.get("message")))


@tagged("post_install", "-at_install", "gz_sign", "gz_adesao_up", "gz_up_ac3")
class TestRpcGzSign(RpcCaso):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.link_email", "True")
        icp.set_param("gz_sign.codigo_exigir", False)
        icp.set_param("gz_sign.codigo_email", "True")
        cls.empresa = cls.env.company
        cls.outra = cls.env["res.company"].create({"name": "Unidade B (AC3)"})
        cls.portal = new_test_user(cls.env, login="ac3_portal_sign", groups="base.group_portal")
        cls.interno = new_test_user(cls.env, login="ac3_interno_sign", groups="base.group_user")
        cls.assinatura_a = new_test_user(
            cls.env, login="ac3_assina_a", groups="base.group_user,gz_sign.group_gz_sign_user",
            company_id=cls.empresa.id, company_ids=[(6, 0, cls.empresa.ids)])
        cls.admin = new_test_user(cls.env, login="ac3_admin_sign",
                                  groups="base.group_user,base.group_system")
        cls.rascunho = cls._pedido("Rascunho")
        cls.enviado = cls._pedido("Enviado")
        cls.enviado.action_enviar()
        cls.cancelado = cls._pedido("Cancelado")
        cls.cancelado.action_enviar()
        cls.cancelado.action_cancelar()
        cls.da_b = cls._pedido("Da unidade B", company_id=cls.outra.id)
        cls.da_b.action_enviar()
        cls.da_b.action_cancelar()
        # Certificado "válido" de mentira: validar de novo o marcaria inválido.
        cls.empresa.sudo().write({"gz_cert_arquivo": base64.b64encode(b"nao-e-um-pfx"),
                                  "gz_cert_senha": "x", "gz_cert_estado": "valido"})

    @classmethod
    def _pedido(cls, assunto, **extra):
        return cls.env["gz.sign.request"].create(dict({
            "documento": base64.b64encode(b"%PDF-1.4 ac3"), "documento_nome": "ac3.pdf",
            "assunto": assunto,
            "signatario_ids": [(0, 0, {"nome": "Rita AC3", "email": "rita.ac3@example.com"})],
        }, **extra))

    # ── privados (vermelhos: no código antigo respondiam por RPC) ─────
    def test_ajudantes_sao_privados(self):
        signatario = self.enviado.signatario_ids
        parceiro = self.env["res.partner"].create({"name": "Origem AC3"})
        chamadas = [
            ("gz.sign.config", "gz_ler", []),
            ("gz.sign.request", "gz_anexos_do_signatario", [self.enviado.ids, signatario.id]),
            ("gz.sign.request", "gz_exige_percorrer", [self.enviado.ids]),
            ("gz.sign.signer", "gz_enviar_codigo", [signatario.ids]),
            ("gz.sign.signer", "gz_conferir_codigo", [signatario.ids, "000000"]),
            ("gz.sign.servico", "gz_situacao", [parceiro.id]),
            ("gz.sign.servico", "gz_preparar", [parceiro.id]),
            ("gz.sign.servico", "gz_abrir", [parceiro.id]),
            ("res.company", "gz_selar_pdf", [self.empresa.ids, "JVBERi0xLjQK", "forjado"]),
        ]
        falhas = []
        for usuario in (self.portal, self.interno):
            self._entrar(usuario)
            for modelo, metodo, args in chamadas:
                self._colher(falhas, self._privado, usuario.login, modelo, metodo, args)
        self._sem_falhas(falhas, "ajudantes do gz_sign respondendo por RPC")
        signatario.invalidate_recordset()
        self.assertFalse(signatario.codigo_envios, "nenhum código saiu pelo RPC")

    def test_certificado_so_o_administrador_valida(self):
        falhas = []
        for usuario in (self.portal, self.interno):
            self._entrar(usuario)
            self._colher(falhas, self._barrado, usuario.login, "res.company",
                         "action_gz_validar_certificado", [self.empresa.ids])
        self._sem_falhas(falhas, "certificado validado por quem não é administrador")
        self.empresa.invalidate_recordset()
        self.assertEqual(self.empresa.sudo().gz_cert_estado, "valido",
                         "quem não é administrador não mexeu no certificado")
        # Guarda: o administrador continua validando (o arquivo de mentira dá "inválido").
        self._entrar(self.admin)
        resultado, erro = self._rpc("res.company", "action_gz_validar_certificado",
                                    [self.empresa.ids], botao=True)
        self.assertFalse(erro, erro and erro.get("message"))
        self.empresa.invalidate_recordset()
        self.assertEqual(self.empresa.sudo().gz_cert_estado, "invalido")

    # ── botões: conferência antes do sudo (guardas: a leitura sem sudo já barrava) ──
    def test_botoes_do_pedido_conferem_o_acesso(self):
        botoes = [
            ("action_enviar", self.rascunho, "rascunho"),
            ("action_reenviar", self.enviado, "enviado"),
            ("action_cancelar", self.enviado, "enviado"),
            ("action_reabrir", self.cancelado, "cancelado"),
            ("action_enviar_copia", self.enviado, "enviado"),
        ]
        hash_antes = self.enviado.signatario_ids.token_hash
        falhas = []
        for usuario in (self.portal, self.interno):
            self._entrar(usuario)
            for metodo, pedido, estado in botoes:
                self._colher(falhas, self._barrado, usuario.login, "gz.sign.request", metodo,
                             [pedido.ids], {"context": {"gz_sign_motivo": "RPC",
                                                        "gz_sign_avisar": True}})
                pedido.invalidate_recordset()
                if pedido.state != estado:
                    falhas.append("%s → %s mudou %s para %s" % (usuario.login, metodo,
                                                                 pedido.name, pedido.state))
        self._sem_falhas(falhas, "botões do pedido por RPC")
        self.enviado.signatario_ids.invalidate_recordset()
        self.assertEqual(self.enviado.signatario_ids.token_hash, hash_antes,
                         "nenhum link novo saiu pelo RPC")
        self.assertFalse(self.enviado.motivo_cancelamento)

    def test_outra_unidade_e_quem_pode(self):
        """Duas empresas: quem assina pela A não reabre o pedido da B; na própria, o botão anda."""
        self._entrar(self.assinatura_a)
        self._barrado(self.assinatura_a.login, "gz.sign.request", "action_reabrir",
                      [self.da_b.ids])
        self.da_b.invalidate_recordset()
        self.assertEqual(self.da_b.state, "cancelado")
        resultado, erro = self._rpc("gz.sign.request", "action_reabrir", [self.cancelado.ids],
                                    botao=True)
        self.assertFalse(erro, erro and erro.get("message"))
        self.cancelado.invalidate_recordset()
        self.assertEqual(self.cancelado.state, "rascunho")


@tagged("post_install", "-at_install", "gz_sign", "gz_adesao_up", "gz_up_inta4")
class TestRpcResidualGzSign(RpcCaso):
    """INTA4 (16/10/2026; `pedidos_inta4.md` A.5): os dois botões que a varredura da AC3 não pegou —
    "Reenviar" do signatário (`action_gz_reenviar`: a entrega grava o token novo e manda o link em
    `sudo`) e "Baixar" do Cofre (`action_gz_baixar_assinado`: registra na trilha em `sudo`). A
    conferência explícita fica antes do `sudo`. Guardas: no Odoo 19 a leitura do campo já conferia o
    ACL e a regra (`fetch` → `check_access`), então portal, interno sem grupo e quem assina por OUTRA
    unidade já eram barrados; o teste segura isso se a ordem do método mudar."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.link_email", "True")
        icp.set_param("gz_sign.codigo_exigir", False)
        cls.outra = cls.env["res.company"].create({"name": "Unidade B (INTA4)"})
        cls.portal = new_test_user(cls.env, login="inta4_portal_sign", groups="base.group_portal")
        cls.interno = new_test_user(cls.env, login="inta4_interno_sign", groups="base.group_user")
        cls.assina_b = new_test_user(
            cls.env, login="inta4_assina_b", groups="base.group_user,gz_sign.group_gz_sign_user",
            company_id=cls.outra.id, company_ids=[(6, 0, cls.outra.ids)])
        cls.enviado = cls.env["gz.sign.request"].create({
            "documento": base64.b64encode(b"%PDF-1.4 inta4"), "documento_nome": "inta4.pdf",
            "assunto": "Reenvio INTA4",
            "signatario_ids": [(0, 0, {"nome": "Rita INTA4", "email": "rita.inta4@example.com"})]})
        cls.enviado.action_enviar()

    def test_reenviar_e_baixar_conferem_o_acesso(self):
        signatario = self.enviado.signatario_ids
        hash_antes = signatario.token_hash
        logs_antes = len(self.enviado.sudo().log_ids) if "log_ids" in self.enviado._fields else 0
        falhas = []
        for usuario in (self.portal, self.interno, self.assina_b):
            self._entrar(usuario)
            self._colher(falhas, self._barrado, usuario.login, "gz.sign.signer",
                         "action_gz_reenviar", [signatario.ids])
            self._colher(falhas, self._barrado, usuario.login, "gz.sign.request",
                         "action_gz_baixar_assinado", [self.enviado.ids])
        self._sem_falhas(falhas, "botões do signatário e do Cofre por RPC")
        signatario.invalidate_recordset()
        self.assertEqual(signatario.token_hash, hash_antes, "nenhum link novo saiu pelo RPC")
        if "log_ids" in self.enviado._fields:
            self.enviado.invalidate_recordset()
            self.assertEqual(len(self.enviado.sudo().log_ids), logs_antes)
