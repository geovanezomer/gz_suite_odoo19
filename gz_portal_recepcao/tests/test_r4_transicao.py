# -*- coding: utf-8 -*-
"""R4 — a transição: os links por token da página de termos desligados por unidade e o assistente
que arquiva os usuários internos de Conferência da unidade.

* chave desligada (o padrão): o link convive, como sempre;
* ligada: "Esta página foi substituída pela Gestão de Contratos", sem dado nenhum; a sessão aberta
  pelo link cai; o link de outra unidade ainda ligada continua só com ela; o token inexistente
  segue com a página neutra; nada é apagado e desligar devolve o link; gerar/prorrogar recusados;
* o assistente arquiva só quem tem a Conferência da unidade (nunca o administrador nem o
  responsável), deixa registro e reativa.

Vermelhos: todos (na `r3` a chave, a página e o assistente não existem)."""
import secrets

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_contratos_clinica.tests.test_pagina_multiunidade import NAVEGADOR, _Cenario

SUBSTITUIDA = "Esta página foi substituída pela Gestão de Contratos"


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4TransicaoLinks(HttpCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar(cls.env)

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR

    def _link(self, empresas, nome="Ana — recepção (r4)"):
        link = self.env["gz.termo.link"].create({"name": nome,
                                                 "company_ids": [Command.set(empresas.ids)]})
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        return link, url.rsplit("/gz/termos/", 1)[1]

    def _entrar(self, token):
        return self.url_open("/gz/termos/%s" % token, allow_redirects=False)

    def test_padrao_convive_e_ligada_substitui_sem_dado(self):
        link, token = self._link(self.emp_a)
        self.assertFalse(self.emp_a.gz_rc_links_desligados, "o padrão é conviver")
        self.assertEqual(self._entrar(token).status_code, 303)
        self.assertIn("Alice Unidade A", self.url_open("/gz/termos/painel").text)
        # a sessão já aberta pelo link: a próxima requisição já é a página substituída
        self.emp_a.gz_rc_links_desligados = True
        painel = self.url_open("/gz/termos/painel", allow_redirects=False)
        self.assertEqual(painel.status_code, 410)
        self.assertIn(SUBSTITUIDA, painel.text)
        self.assertNotIn("Alice", painel.text)
        self.assertNotIn("/gz/termos/painel/pdf/", painel.text)
        self.assertEqual(painel.headers.get("Cache-Control"), "no-store, max-age=0")
        self.assertEqual(self.url_open("/gz/termos/painel/pdf/%d" % self.t_a.id,
                                       allow_redirects=False).status_code, 404,
                         "o PDF também não sai")
        # entrar de novo pelo token
        self.opener.cookies.clear()
        entrada = self._entrar(token)
        self.assertEqual(entrada.status_code, 410)
        self.assertIn(SUBSTITUIDA, entrada.text)
        # o token que não existe continua neutro (não revela a transição)
        neutro = self._entrar(secrets.token_urlsafe(32))
        self.assertEqual(neutro.status_code, 404)
        self.assertNotIn(SUBSTITUIDA, neutro.text)
        # nada apagado; desligar a chave devolve o link
        link.invalidate_recordset()
        self.assertTrue(link.active and link.token_hash)
        self.assertTrue(self.env["gz.termo.link.log"].sudo().search_count(
            [("link_id", "=", link.id), ("acao", "=", "abriu")]))
        self.emp_a.gz_rc_links_desligados = False
        self.assertEqual(self._entrar(token).status_code, 303)

    def test_link_de_duas_unidades_fica_so_com_a_ligada(self):
        _link, token = self._link(self.emp_a | self.emp_b, "Comercial A e B (r4)")
        self.emp_a.gz_rc_links_desligados = True
        self.assertEqual(self._entrar(token).status_code, 303)
        html = self.url_open("/gz/termos/painel").text
        self.assertIn("Bruno Unidade B", html)
        self.assertNotIn("Alice Unidade A", html)
        self.assertEqual(self.url_open("/gz/termos/painel/pdf/%d" % self.t_a.id,
                                       allow_redirects=False).status_code, 404)

    def test_gerar_e_prorrogar_recusados_com_a_chave(self):
        link, _token = self._link(self.emp_c)
        self.emp_c.gz_rc_links_desligados = True
        with self.assertRaisesRegex(UserError, "estão desligados"):
            link.action_gerar()
        with self.assertRaisesRegex(UserError, "estão desligados"):
            link.action_prorrogar()


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4ArquivarConferencia(HttpCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.unidade = self.env["res.company"].create({"name": "Unidade arquivar (r4)",
                                                       "gz_rc_ligada": True})
        self.outra = self.env["res.company"].create({"name": "Outra arquivar (r4)"})
        self.admin = new_test_user(self.env, login="admin_r4_arq", groups="base.group_system",
                                   company_id=self.unidade.id,
                                   company_ids=[(6, 0, (self.unidade | self.outra).ids)])
        conferencia = "base.group_user,gz_clinica_adesao.group_conferencia"
        self.sec = new_test_user(self.env, login="sec_r4_arq", name="Sônia Secretária",
                                 groups=conferencia, company_id=self.unidade.id,
                                 company_ids=[(6, 0, self.unidade.ids)])
        self.sec_duas = new_test_user(self.env, login="sec2_r4_arq", name="Dora Duas",
                                      groups=conferencia, company_id=self.unidade.id,
                                      company_ids=[(6, 0, (self.unidade | self.outra).ids)])
        self.responsavel = new_test_user(self.env, login="resp_r4_arq", name="Rui Responsável",
                                         groups=conferencia, company_id=self.unidade.id,
                                         company_ids=[(6, 0, self.unidade.ids)])
        self.unidade.gz_adesao_responsavel_ids = [(6, 0, self.responsavel.ids)]
        self.da_outra = new_test_user(self.env, login="sec3_r4_arq", groups=conferencia,
                                      company_id=self.outra.id,
                                      company_ids=[(6, 0, self.outra.ids)])

    def _assistente(self, acao="arquivar"):
        Assistente = self.env["gz.recepcao.arquivar.conferencia"].with_user(self.admin) \
            .with_context(allowed_company_ids=(self.unidade | self.outra).ids)
        return Assistente.create({"unidade_id": self.unidade.id, "acao": acao})

    def test_arquiva_so_a_conferencia_da_unidade_e_reativa(self):
        assistente = self._assistente()
        self.assertEqual(assistente.usuario_ids, self.sec | self.sec_duas,
                         "nem o responsável, nem o administrador, nem o de outra unidade")
        self.assertIn("Dora Duas", assistente.aviso)
        assistente.action_aplicar()
        self.assertFalse(self.sec.active or self.sec_duas.active)
        self.assertTrue(self.responsavel.active and self.da_outra.active and self.admin.active)
        self.assertTrue(self.sec.exists(), "só arquiva, nunca apaga")
        self.assertIn("arquivado", " ".join(self.sec.partner_id.message_ids.mapped("body")))
        reativar = self._assistente("reativar")
        self.assertEqual(reativar.usuario_ids, self.sec | self.sec_duas)
        reativar.action_aplicar()
        self.assertTrue(self.sec.active and self.sec_duas.active)

    def test_so_o_administrador_e_nao_o_responsavel(self):
        assistente = self._assistente()
        assistente.usuario_ids = [(4, self.responsavel.id)]
        with self.assertRaisesRegex(UserError, "não podem ser arquivados"):
            assistente.action_aplicar()
        self.assertTrue(self.responsavel.active)
        gestor = new_test_user(self.env, login="gestor_r4_arq",
                               groups="base.group_user,gz_clinica.group_gestor",
                               company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        with self.assertRaises(Exception):
            self.env["gz.recepcao.arquivar.conferencia"].with_user(gestor).create(
                {"unidade_id": self.unidade.id}).action_aplicar()

    def test_r4e_quem_tem_outro_papel_nao_e_arquivado(self):
        """R4e (BAIXO da auditoria funcional R4): a secretária que também é "Recepção (Clínica)"
        (agenda, check-in) NÃO é arquivada — fica no aviso "não arquivado: usa também …"."""
        recepcao = new_test_user(
            self.env, login="sec4_r4_arq", name="Kátia Recepção",
            groups="base.group_user,gz_clinica_adesao.group_conferencia,gz_clinica.group_recepcao",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        assistente = self._assistente()
        self.assertEqual(assistente.usuario_ids, self.sec | self.sec_duas)
        self.assertNotIn(recepcao, assistente.usuario_ids)
        nome_grupo = self.env.ref("gz_clinica.group_recepcao").display_name
        self.assertIn("Não arquivado: Kátia Recepção usa também %s" % nome_grupo, assistente.aviso)
        self.assertNotIn("Sônia Secretária usa também", assistente.aviso)
        # acrescentada à mão: o Aplicar recusa e ninguém é arquivado
        assistente.usuario_ids = [(4, recepcao.id)]
        with self.assertRaisesRegex(UserError, "não podem ser arquivados"):
            assistente.action_aplicar()
        self.assertTrue(recepcao.active and self.sec.active)
        self._assistente().action_aplicar()
        self.assertTrue(recepcao.active, "o login da recepção da clínica continua")
        self.assertFalse(self.sec.active)
