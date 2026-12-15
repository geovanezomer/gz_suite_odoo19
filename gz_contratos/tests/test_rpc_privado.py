# -*- coding: utf-8 -*-
"""RPC do gz_contratos (varredura da auditoria de 16/10/2026; decisao_a4 §1 AC3).

`gz.contrato.config` lia parâmetros e o representante em `sudo` com método público: pelo
`call_kw` (que no Odoo 19 não confere acesso), qualquer usuário logado lia. Agora é privado. Os
botões do contrato conferem o acesso ANTES do relatório e das pontes em `sudo`.
"""
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_sign.tests.test_rpc_privado import RpcCaso

CPF = "529.982.247-25"


@tagged("post_install", "-at_install", "gz_contratos", "gz_adesao_up", "gz_up_ac3")
class TestRpcGzContratos(RpcCaso):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        icp = cls.env["ir.config_parameter"].sudo()
        cls.rep = cls.env["res.partner"].create({"name": "Representante AC3",
                                                 "email": "rep.ac3@example.com"})
        icp.set_param("gz_contratos.encarregado_contato", "privacidade@ac3.test")
        # FE1 (19/10/2026): representante da empresa (o parâmetro global saiu).
        cls.env.company.write({"gz_contratos_representante_id": cls.rep.id})
        cls.portal = new_test_user(cls.env, login="ac3_portal_contr", groups="base.group_portal")
        cls.interno = new_test_user(cls.env, login="ac3_interno_contr", groups="base.group_user")
        cls.usuario = new_test_user(
            cls.env, login="ac3_contratos_u",
            groups="base.group_user,gz_contratos.group_gz_contrato_user")
        tipo = cls.env["gz.contrato.tipo"].create({"name": "Tipo AC3", "codigo": "AC3"})
        modelo = cls.env["gz.contrato.modelo"].create({"name": "Modelo AC3", "tipo_id": tipo.id})
        versao = cls.env["gz.contrato.modelo.versao"].create({
            "modelo_id": modelo.id, "corpo": "<p>Contratante {{ contratante.nome }}.</p>"})
        versao.action_publicar()
        tipo.modelo_id = modelo
        cls.contrato = cls.env["gz.contrato"].create({
            "tipo_id": tipo.id, "parte_ids": [(0, 0, {
                "papel": "contratante", "nome": "Paula AC3", "documento": CPF,
                "email": "paula.ac3@example.com"})]})

    def test_configuracao_e_privada(self):
        falhas = []
        for usuario in (self.portal, self.interno):
            self._entrar(usuario)
            self._colher(falhas, self._privado, usuario.login, "gz.contrato.config",
                         "gz_param", ["encarregado_contato"])
            # FE1 (19/10/2026): `gz_representante` saiu; quem assina e o canal do encarregado
            # são ajudantes privados da empresa (leem em `sudo` campos do administrador).
            for metodo in ("_gz_contratos_quem_assina", "_gz_contratos_canal_encarregado"):
                self._colher(falhas, self._privado, usuario.login, "res.company", metodo,
                             [self.env.company.ids])
        self._sem_falhas(falhas, "configuração de contratos lida por RPC")

    def test_botoes_do_contrato_conferem_o_acesso(self):
        falhas = []
        for usuario in (self.portal, self.interno):
            self._entrar(usuario)
            for metodo in ("action_gerar_documento", "action_criar_pedido_assinatura",
                           "action_reexecutar_efeito"):
                self._colher(falhas, self._barrado, usuario.login, "gz.contrato", metodo,
                             [self.contrato.ids])
        self._sem_falhas(falhas, "botões do contrato por RPC")
        self.contrato.invalidate_recordset()
        self.assertEqual(self.contrato.estado, "rascunho", "nada foi gerado pelo RPC")
        self.assertFalse(self.contrato.pdf)
        # Guarda: quem é de Contratos continua gerando pelo botão.
        self._entrar(self.usuario)
        _resultado, erro = self._rpc("gz.contrato", "action_gerar_documento",
                                     [self.contrato.ids], botao=True)
        self.assertFalse(erro, erro and erro.get("message"))
        self.contrato.invalidate_recordset()
        self.assertEqual(self.contrato.estado, "gerado")
