# -*- coding: utf-8 -*-
"""Página dos termos: as abas "Contratos assinados" / "Contratos parados" (PAR1, entrega 1710a).

A página mora aqui; quem preenche a aba dos parados é o autoatendimento (`gz_clinica_adesao`),
pelo ponto de extensão `gz.termo.link._gz_parados_disponivel` e irmãos. Sem o autoatendimento
(o gancho base diz "não"), a página fica como era: sem abas, a lista dos termos assinados, e as
rotas novas respondem a página neutra (404), igual a qualquer "não".
"""
import base64
import hashlib
import re
import secrets
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_sign import log_tokens
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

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
        paciente = env["res.partner"].create({"name": "Rita Abas Termos", "is_paciente": True,
                                              "data_nascimento": NASCIMENTO_ADULTO})
        vinculo = env["gz.clinica.paciente.convenio"].create({
            "paciente_id": paciente.id, "convenio_id": conv.id,
            "numero_identificacao": "UC-PAR1-ABAS"})
        cls.termo = env["gz.contrato"].create({
            "tipo_id": env.ref("gz_contratos_clinica.tipo_termo_adesao").id,
            "company_id": cls.empresa.id, "vinculo_id": vinculo.id})
        final = b"%PDF-1.4\n% PAR1 " + secrets.token_hex(8).encode() + b"\n%%EOF\n"
        pedido = env["gz.sign.request"].create({
            "documento": base64.b64encode(b"%PDF-1.4 original"), "documento_nome": "termo.pdf",
            "company_id": cls.empresa.id, "res_model": "gz.contrato", "res_id": cls.termo.id,
            "state": "assinado", "documento_assinado": base64.b64encode(final),
            "documento_assinado_nome": "assinado.pdf",
            "documento_assinado_hash": hashlib.sha256(final).hexdigest(),
            "codigo_verificacao": secrets.token_urlsafe(9)})
        cls.termo.with_context(gz_contrato_interno=True).write({
            "estado": "assinado", "request_id": pedido.id,
            "data_assinatura": fields.Datetime.now(), "efeito_estado": "executado"})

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
