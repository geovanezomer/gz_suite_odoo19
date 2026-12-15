# -*- coding: utf-8 -*-
"""Login, 2FA, `/my`, a sessão de 120 minutos (A1, A2; PRD-6/Q12 de 11/11/2026: era 30) e o grupo (assistente e travas).

Vermelhos (módulo novo): contra `n67` o portal cai em `/my` depois do login, `/my/account` troca o
nome, e a sessão dura 7 dias."""
import base64
import time
from urllib.parse import parse_qs, unquote, urlsplit

import odoo
from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.auth_totp.models.totp import TIMESTEP, hotp

from .comum import AREA, CSRF, CenarioRecepcao, GRUPO, senha

SEGREDO_TOTP = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


@tagged("post_install", "-at_install", "gz_up_fr1", "gz_portal_recepcao")
class TestR1Login(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()

    def _login(self, usuario, redirect=None):
        self.authenticate(None, None)
        pagina = self.url_open("/web/login").text
        dados = {"login": usuario.login, "password": senha(usuario),
                 "csrf_token": CSRF.search(pagina).group(1)}
        if redirect is not None:
            dados["redirect"] = redirect
        return self.url_open("/web/login", data=dados, allow_redirects=False)

    def test_login_leva_a_area(self):
        resposta = self._login(self.recep[self.u1.id])
        self.assertIn(resposta.status_code, (302, 303))
        self.assertEqual(urlsplit(resposta.headers["Location"]).path, AREA)

    def test_redirect_de_fora_da_area_e_ignorado(self):
        pedido = self.dados[self.u1.id]["conferir"]
        casos = {"/odoo": AREA, "/my": AREA, "//exemplo.com/recepcao/contratos": AREA,
                 "https://exemplo.com" + AREA: AREA,
                 AREA + "/pedido/%d" % pedido.id: AREA + "/pedido/%d" % pedido.id}
        for pedido_redirect, esperado in casos.items():
            with self.subTest(redirect=pedido_redirect):
                resposta = self._login(self.recep[self.u1.id], redirect=pedido_redirect)
                destino = urlsplit(resposta.headers["Location"])
                self.assertEqual(destino.path, esperado)
                self.assertFalse(destino.netloc and "exemplo" in destino.netloc)

    def test_portal_comum_continua_indo_ao_my(self):
        resposta = self._login(self.portal_sem_grupo)
        self.assertEqual(urlsplit(resposta.headers["Location"]).path, "/my")

    def test_2fa_do_usuario_e_depois_a_area(self):
        recep = self.recep[self.u1.id]
        recep.sudo().totp_secret = SEGREDO_TOTP
        self.env.flush_all()
        resposta = self._login(recep)
        destino = urlsplit(resposta.headers["Location"])
        self.assertEqual(destino.path, "/web/login/totp")
        self.assertEqual(unquote(parse_qs(destino.query)["redirect"][0]), AREA)
        tela = self.url_open(resposta.headers["Location"]).text
        codigo = "%06d" % hotp(base64.b32decode(SEGREDO_TOTP), int(time.time() / TIMESTEP))
        depois = self.url_open("/web/login/totp", data={
            "totp_token": codigo, "csrf_token": CSRF.search(tela).group(1),
            "redirect": AREA}, allow_redirects=False)
        self.assertIn(depois.status_code, (302, 303), depois.text[:300])
        self.assertEqual(urlsplit(depois.headers["Location"]).path, AREA)
        self.assertEqual(self._get(AREA).status_code, 200)

    def test_my_nao_e_a_casa_dela(self):
        self._entrar(self.recep[self.u1.id])
        for caminho in ("/my", "/my/home", "/my/account"):
            with self.subTest(caminho=caminho):
                resposta = self._get(caminho)
                self.assertEqual(urlsplit(resposta.headers.get("Location", "")).path, AREA)
        # /odoo leva ao /my (portal), que leva à área: nunca o painel.
        final = self.url_open("/odoo")
        self.assertEqual(urlsplit(final.url).path, AREA)

    def test_nao_troca_o_proprio_nome_nem_apaga_a_conta(self):
        recep = self.recep[self.u1.id]
        self._entrar(recep)
        token = self._csrf(self.url_open(AREA).text)
        self.url_open("/my/account", data={"name": "Outra Pessoa", "email": "x@exemplo.com",
                                           "csrf_token": token}, allow_redirects=False)
        self.url_open("/my/deactivate_account", data={
            "validation": recep.login, "password": senha(recep), "csrf_token": token},
            allow_redirects=False)
        recep.invalidate_recordset()
        self.assertEqual(recep.name, "Rosana Recepção ALF")
        self.assertTrue(recep.active)

    def test_my_security_continua(self):
        self._entrar(self.recep[self.u1.id])
        self.assertEqual(self._get("/my/security").status_code, 200)


@tagged("post_install", "-at_install", "gz_up_fr1", "gz_portal_recepcao")
class TestR1Sessao(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()

    def _sessao(self):
        return odoo.http.root.session_store.get(self.opener.cookies["session_id"])

    def _envelhecer(self, minutos):
        sessao = self._sessao()
        sessao["gz_rc_ultimo"] = time.time() - minutos * 60
        odoo.http.root.session_store.save(sessao)

    def test_sessao_fecha_depois_de_120_minutos_sem_uso(self):
        """PRD-6 (Q12, 11/11/2026): o padrão é 120 minutos (um turno de balcão), não 30."""
        recep = self.recep[self.u1.id]
        self._entrar(recep)
        self.assertEqual(self._get(AREA).status_code, 200)
        self.assertIn("gz_rc_ultimo", self._sessao())
        self._envelhecer(119)
        self.assertEqual(self._get(AREA).status_code, 200, "119 minutos: ainda vale")
        self._envelhecer(121)
        resposta = self._get(AREA)
        self.assertIn(resposta.status_code, (302, 303))
        self.assertIn("/web/login", resposta.headers["Location"])
        segunda = self._get(AREA)
        self.assertIn("/web/login", segunda.headers.get("Location", ""), "continua fora")
        self.assertTrue(self.env["gz.recepcao.log"].search_count(
            [("usuario_id", "=", recep.id), ("ato", "=", "expirou")]))

    def test_vale_tambem_para_o_rpc_da_mesma_sessao(self):
        self._entrar(self.recep[self.u1.id])
        self._get(AREA)
        self._envelhecer(125)
        with self.assertRaises(JsonRpcException) as erro:
            self.make_jsonrpc_request("/web/dataset/call_kw", {
                "model": "res.partner", "method": "search_read", "args": [[]],
                "kwargs": {"fields": ["id"], "limit": 1}})
        self.assertIn("SessionExpired", erro.exception.args[0])

    def test_tempo_configuravel(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_portal_recepcao.inatividade_minutos", "10")
        self._entrar(self.recep[self.u1.id])
        pagina = self._get(AREA).text
        self.assertIn('data-segundos="600"', pagina)
        self._envelhecer(11)
        self.assertIn(self._get(AREA).status_code, (302, 303))

    def test_quem_nao_e_da_area_nao_tem_o_tempo_curto(self):
        self._entrar(self.portal_sem_grupo)
        self._get(AREA)                                   # 404, sem marcar a sessão
        self.assertNotIn("gz_rc_ultimo", self._sessao())

    def test_continuar_renova(self):
        self._entrar(self.recep[self.u1.id])
        token = self._csrf(self._get(AREA).text)
        self._envelhecer(29)
        resposta = self.url_open(AREA + "/continuar", data={"csrf_token": token})
        self.assertEqual(resposta.json()["ok"], True)
        self.assertGreater(self._sessao()["gz_rc_ultimo"], time.time() - 60)


@tagged("post_install", "-at_install", "gz_up_fr1", "gz_portal_recepcao")
class TestR1Grupo(CenarioRecepcao, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()
        cls.grupo = cls.env.ref(GRUPO)

    def test_interno_com_o_grupo_e_recusado_pelo_nucleo(self):
        with self.assertRaises(ValidationError):
            self.interno.write({"group_ids": [(4, self.grupo.id)]})

    def test_grupo_nunca_no_usuario_modelo_do_portal(self):
        modelo = self.env.ref("base.template_portal_user_id")
        with self.assertRaisesRegex(ValidationError, "usuário modelo do portal"):
            modelo.write({"group_ids": [(4, self.grupo.id)]})
        with self.assertRaisesRegex(ValidationError, "usuário modelo do portal"):
            self.grupo.write({"user_ids": [(4, modelo.id)]})

    def test_recepcao_nao_e_responsavel_da_unidade(self):
        recep = self.recep[self.u1.id]
        with self.assertRaisesRegex(ValidationError, "responsável"):
            self.u1.write({"gz_adesao_responsavel_ids": [(4, recep.id)]})
        outro = new_test_user(self.env, login="rc_futura", groups="base.group_portal",
                              company_id=self.u2.id, company_ids=[(6, 0, self.u2.ids)])
        self.u2.write({"gz_adesao_responsavel_ids": [(4, outro.id)]})
        with self.assertRaisesRegex(ValidationError, "responsável"):
            outro.write({"group_ids": [(4, self.grupo.id)]})

    def test_assistente_cria_a_recepcionista_portal(self):
        assistente = self.env["gz.recepcao.dar.acesso"].create({
            "modo": "novo", "nome": "Nara Nova", "email": "nara.recepcao@exemplo.com",
            "unidade_ids": [(6, 0, (self.u3 | self.u4).ids)]})
        assistente.action_aplicar()
        nova = self.env["res.users"].search([("login", "=", "nara.recepcao@exemplo.com")])
        self.assertTrue(nova.share)
        self.assertTrue(nova._gz_rc_eh_recepcao())
        self.assertEqual(nova.company_ids, self.u3 | self.u4)
        self.assertIn("Acesso à Gestão de Contratos dado por", nova.partner_id.message_ids[:1].body)

    def test_assistente_recusa_interno_e_tira_o_acesso(self):
        with self.assertRaisesRegex(UserError, "usuário interno"):
            self.env["gz.recepcao.dar.acesso"].create({
                "modo": "existente", "usuario_id": self.interno.id,
                "unidade_ids": [(6, 0, self.u1.ids)]}).action_aplicar()
        recep = self.recep[self.u1.id]
        self.env["gz.recepcao.dar.acesso"].create({
            "acao": "tirar", "usuario_id": recep.id}).action_aplicar()
        self.assertFalse(recep._gz_rc_eh_recepcao())
        self.env["gz.recepcao.dar.acesso"].create({
            "modo": "existente", "usuario_id": recep.id,
            "unidade_ids": [(6, 0, (self.u1 | self.u5).ids)]}).action_aplicar()
        self.assertTrue(recep._gz_rc_eh_recepcao())
        self.assertEqual(recep.company_ids, self.u1 | self.u5)

    def test_assistente_so_do_administrador(self):
        gestor = new_test_user(self.env, login="rc_gestor", groups="base.group_user,gz_clinica.group_gestor",
                               company_id=self.u1.id, company_ids=[(6, 0, self.u1.ids)])
        from odoo.exceptions import AccessError
        with self.assertRaises(AccessError):
            self.env["gz.recepcao.dar.acesso"].with_user(gestor).create({
                "modo": "novo", "nome": "X", "email": "x@exemplo.com",
                "unidade_ids": [(6, 0, self.u1.ids)]})
