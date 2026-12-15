# -*- coding: utf-8 -*-
"""Token fora do log de requisição (achado 6 da auditoria de 16/10/2026; decisao_a4 §1 AC3).

A linha de requisição (`odoo/service/server.py`, `CommonRequestHandler.log_request` →
logger `werkzeug`) escrevia o caminho inteiro: `GET /gz/termos/<token>`, `/gz/sign/<token>`,
`/adesao/r/<id>/<token>`... Quem lia o log do servidor reabria a página.

Os vermelhos fazem a requisição de verdade (HttpCase) e leem o que o logger recebeu
(`assertLogs`): no código antigo o token está lá. Um prefixo por módulo dono — o deste e os dos
módulos que o registram (`gz_contratos_clinica`, `gz_clinica_adesao`), quando instalados.
"""
import importlib
import logging
import secrets
import sys

from odoo.tests import HttpCase, TransactionCase, tagged

NAVEGADOR = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/129.0 Mobile Safari/537.36"}
MODULO = "odoo.addons.gz_sign.log_tokens"
MARCA = "_gz_sign_mascara_tokens"


def _instalado(env, modulo):
    return bool(env["ir.module.module"].sudo().search_count(
        [("name", "=", modulo), ("state", "=", "installed")]))


@tagged("post_install", "-at_install", "gz_sign", "gz_adesao_up", "gz_up_ac3")
class TestTokenForaDoLog(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.link_email", "True")
        icp.set_param("gz_sign.codigo_exigir", False)
        cls.pedido = cls.env["gz.sign.request"].create({
            "documento": b"JVBERi0xLjQK",   # PDF mínimo em base64
            "documento_nome": "termo.pdf",
            "assunto": "Termo (teste do log)",
            "signatario_ids": [(0, 0, {"nome": "Lia Log", "email": "lia.log@example.com"})],
        })
        cls.pedido.action_enviar()
        cls.signatario = cls.pedido.signatario_ids[0]

    def _log_de(self, caminho, logger="werkzeug", nivel="INFO", **kw):
        """O que o logger recebeu durante UMA requisição (a linha sai antes do cabeçalho)."""
        with self.assertLogs(logger, level=nivel) as captura:
            self.url_open(caminho, headers=NAVEGADOR, allow_redirects=False, **kw)
        return "\n".join(captura.output)

    def _sem_token(self, caminho, segredo, mascarado, **kw):
        linhas = self._log_de(caminho, **kw)
        self.assertIn(mascarado.split("***")[0], linhas,
                      "controle: a linha da requisição de %s foi capturada" % mascarado)
        self.assertNotIn(segredo, linhas, "o token de %s saiu em claro no log de requisição:\n%s"
                         % (mascarado, linhas))
        self.assertIn(mascarado, linhas, "o caminho sai mascarado como …/<prefixo>***")

    # ── vermelhos: um por prefixo ────────────────────────────────────
    def test_link_de_assinatura_sem_token_no_log(self):
        token = self.signatario._gz_gerar_token()
        self._sem_token("/gz/sign/%s" % token, token, "/gz/sign/***")
        self._sem_token("/gz/sign/%s/documento" % token, token, "/gz/sign/***/documento")

    def test_codigo_de_verificacao_sem_token_no_log(self):
        codigo = self.pedido.codigo_verificacao
        self.assertTrue(codigo, "premissa: o envio gera o código de verificação")
        self._sem_token("/gz/verificar/%s" % codigo, codigo, "/gz/verificar/***")

    def test_pagina_de_termos_sem_token_no_log(self):
        if not _instalado(self.env, "gz_contratos_clinica"):
            self.skipTest("gz_contratos_clinica não instalado")
        link = self.env["gz.termo.link"].create({"name": "Ana — log",
                                                 "company_id": self.env.company.id})
        url = link.action_gerar()["context"]["default_url"]
        token = url.rsplit("/gz/termos/", 1)[1]
        self.assertGreater(len(token), 30, "premissa: token de verdade")
        self._sem_token("/gz/termos/%s" % token, token, "/gz/termos/***")

    def test_links_do_autoatendimento_sem_token_no_log(self):
        if not _instalado(self.env, "gz_clinica_adesao"):
            self.skipTest("gz_clinica_adesao não instalado")
        segredo = secrets.token_urlsafe(24)
        bilhete = "%s.%s" % (1999999999, secrets.token_hex(16))
        for caminho, mascarado, chave in (
                ("/adesao/r/7/%s" % segredo, "/adesao/r/***", segredo),
                ("/adesao/k/%s" % segredo, "/adesao/k/***", segredo),
                ("/adesao/documentos/7/%s" % segredo, "/adesao/documentos/***", segredo),
                ("/adesao/documentos/agora/7/%s" % bilhete, "/adesao/documentos/***", bilhete)):
            with self.subTest(caminho=mascarado):
                self._sem_token(caminho, chave, mascarado)
        # O aviso de CSRF do `odoo.http` também escreve o caminho (POST sem csrf_token).
        linhas = self._log_de("/adesao/documentos/7/%s" % segredo, logger="odoo.http",
                              nivel="WARNING", data={"x": "1"}, method="POST")
        self.assertNotIn(segredo, linhas, "o aviso de CSRF escreveu o token:\n%s" % linhas)
        self.assertIn("/adesao/documentos/***", linhas)


@tagged("post_install", "-at_install", "gz_sign", "gz_adesao_up", "gz_up_ac3")
class TestFiltroDoLog(TransactionCase):
    """O filtro em si: um só por logger, sobrevive à recarga e não mexe no resto do log."""

    def _modulo(self):
        modulo = sys.modules.get(MODULO)
        self.assertIsNotNone(modulo, "o filtro do log (gz_sign/log_tokens.py) não está carregado")
        return modulo

    def _nossos(self, nome):
        return [f for f in logging.getLogger(nome).filters if getattr(f, MARCA, False)]

    def test_um_filtro_por_logger_mesmo_recarregando(self):
        modulo = self._modulo()
        antes = {nome: self._nossos(nome) for nome in ("werkzeug", "odoo.http")}
        for nome, filtros in antes.items():
            self.assertEqual(len(filtros), 1, "um filtro só em %s" % nome)
        self.assertIs(antes["werkzeug"][0], antes["odoo.http"][0], "o mesmo filtro nos dois")
        recarregado = importlib.reload(modulo)
        recarregado.registrar("/gz/sign/", 1, exceto=("cofre",))   # o __init__ registra de novo
        for nome, filtros in antes.items():
            depois = self._nossos(nome)
            self.assertEqual(len(depois), 1, "recarregar não duplica o filtro em %s" % nome)
            self.assertIs(depois[0], filtros[0], "e reaproveita o que já estava pendurado")
        self.assertIn("/gz/sign/", recarregado.prefixos(),
                      "os prefixos registrados antes da recarga continuam valendo")
        self.assertEqual(recarregado.mascarar("GET /gz/sign/abc HTTP/1.1"),
                         "GET /gz/sign/*** HTTP/1.1")

    def test_mascara_so_o_que_e_token(self):
        mascarar = self._modulo().mascarar
        casos = {
            '"GET /gz/sign/AbC_-9/assinar?x=1 HTTP/1.1" 200 -':
                '"GET /gz/sign/***/assinar?x=1 HTTP/1.1" 200 -',
            '"GET /gz/sign/cofre/zip/5 HTTP/1.1" 200 -': '"GET /gz/sign/cofre/zip/5 HTTP/1.1" 200 -',
            '"GET /web/login HTTP/1.1" 200 -': '"GET /web/login HTTP/1.1" 200 -',
            "texto sem caminho": "texto sem caminho",
        }
        prefixos = self._modulo().prefixos()
        if "/gz/termos/" in prefixos:
            casos['"GET /gz/termos/painel/pdf/3 HTTP/1.1" 200 -'] = \
                '"GET /gz/termos/painel/pdf/3 HTTP/1.1" 200 -'
        if "/adesao/r/" in prefixos:
            casos["GET /adesao/r/12/tok HTTP/1.1"] = "GET /adesao/r/*** HTTP/1.1"
            casos["GET /adesao/api/opcoes HTTP/1.1"] = "GET /adesao/api/opcoes HTTP/1.1"
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(mascarar(entrada), esperado)

    def test_registro_do_logger_chega_mascarado(self):
        self._modulo()
        with self.assertLogs("werkzeug", level="INFO") as captura:
            logging.getLogger("werkzeug").info('%s - - [x] "%s" %s %s', "127.0.0.1",
                                               "GET /gz/sign/SEGREDO123 HTTP/1.1", 200, "-")
            logging.getLogger("werkzeug").info("sem argumentos /gz/sign/OUTRO456")
            logging.getLogger("werkzeug").info("%(p)s", {"p": "/gz/sign/MAPA789"})
            logging.getLogger("werkzeug").info("número %s e objeto %r", 7, ["/gz/sign/x"])
        saida = "\n".join(captura.output)
        for segredo in ("SEGREDO123", "OUTRO456", "MAPA789"):
            self.assertNotIn(segredo, saida)
        self.assertIn('"GET /gz/sign/*** HTTP/1.1" 200 -', saida)
        self.assertIn("número 7 e objeto ['/gz/sign/x']", saida,
                      "argumento que não é texto passa como veio")
