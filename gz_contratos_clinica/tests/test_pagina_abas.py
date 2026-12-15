# -*- coding: utf-8 -*-
"""Página dos termos: as abas "Contratos assinados" / "Contratos parados" (PAR1, entrega 1710a).

A página mora aqui; quem preenche a aba dos parados é o autoatendimento (`gz_clinica_adesao`),
pelo ponto de extensão `gz.termo.link._gz_parados_disponivel` e irmãos. Sem o autoatendimento
(o gancho base diz "não"), a página fica como era: sem abas, a lista dos termos assinados, e as
rotas novas respondem a página neutra (404), igual a qualquer "não".
"""
import re
import secrets
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from odoo.addons.gz_sign import log_tokens
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_clinica.tests import fabrica

from . import fabrica as fabrica_termo

NAVEGADOR = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/126.0 Safari/537.36")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_par1")
class TestPaginaAbas(HttpCase):
    """Testes da tarefa PAR1 (lado da página, `gz_contratos_clinica`)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        env = cls.env
        cls.empresa = env["res.company"].create({"name": "Unidade Abas PAR1"})
        conv = env["res.partner"].create({
            "name": "Cooperativa Abas PAR1", "is_company": True, "is_convenio": True,
            "convenio_company_id": cls.empresa.id})
        vinculo = fabrica.titular(env, conv, nome="Rita Abas Termos", uc="UC-PAR1-ABAS")
        cls.termo = fabrica_termo.termo(vinculo, "adesao", cls.empresa, efeito="executado",
                                        original=b"%PDF-1.4 original",
                                        final=fabrica_termo.pdf_final("PAR1"))

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR
        link = self.env["gz.termo.link"].create({"name": "Bia — recepção", "company_id":
                                                 self.empresa.id})
        url = link.action_gerar()["context"]["default_url"]
        resposta = self.url_open("/gz/termos/%s" % url.rsplit("/gz/termos/", 1)[1],
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)

    def _neutro(self):
        resposta = self.url_open("/gz/termos/%s" % ("y" * 43), allow_redirects=False)
        self.assertEqual(resposta.status_code, 404)
        return resposta.content

    def test_sem_o_autoatendimento_a_pagina_fica_como_era(self):
        Link = type(self.env["gz.termo.link"])
        with patch.object(Link, "_gz_parados_disponivel", lambda self: False):
            neutro = self._neutro()
            for params in (None, {"aba": "parados"}):
                html = self.url_open("/gz/termos/painel", params=params,
                                     allow_redirects=False).text
                with self.subTest(params=params):
                    self.assertNotIn("Contratos parados", html)
                    self.assertNotIn('class="gz-abas"', html, "sem abas")
                    self.assertIn("/gz/termos/painel/pdf/%s" % self.termo.id, html,
                                  "a lista dos termos assinados, como antes")
                    self.assertIn("Hash do PDF assinado", html)
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
            for resposta in (
                    self.url_open("/gz/termos/painel/whatsapp/1", allow_redirects=False),
                    self.url_open("/gz/termos/painel/reenviar/1", data={"csrf_token": csrf},
                                  allow_redirects=False)):
                self.assertEqual(resposta.status_code, 404)
                self.assertEqual(resposta.content, neutro)

    def test_com_o_autoatendimento_as_duas_abas(self):
        # Achado P1 da auditoria da par1 (PAR2): este módulo instala sem o autoatendimento, e
        # então a página é a de antes (o teste de cima) — aqui não há aba a conferir.
        if "gz.clinica.adesao" not in self.env:
            self.skipTest("gz_clinica_adesao não instalado: a página fica sem abas")
        html = self.url_open("/gz/termos/painel", allow_redirects=False).text
        self.assertIn('class="gz-abas"', html)
        self.assertIn("Contratos assinados", html)
        self.assertIn("Contratos parados", html)
        self.assertIn("/gz/termos/painel/pdf/%s" % self.termo.id, html,
                      "a aba padrão é a dos assinados, sem mudança")

    def test_rotas_novas_sem_credencial_no_caminho(self):
        """As rotas novas vivem na sessão (como `painel/pdf/<id>`): o filtro do log deixa o caminho
        inteiro porque não há token nele; o da entrada continua mascarado."""
        for caminho in ("/gz/termos/painel/whatsapp/12", "/gz/termos/painel/reenviar/12"):
            linha = '"GET %s HTTP/1.1" 303 -' % caminho
            self.assertEqual(log_tokens.mascarar(linha), linha)
        token = secrets.token_urlsafe(32)
        self.assertNotIn(token, log_tokens.mascarar('"GET /gz/termos/%s HTTP/1.1"' % token))
