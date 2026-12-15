# -*- coding: utf-8 -*-
"""Páginas com token no endereço não vazam o endereço pelo `Referer` (A18, 15/10/2026).

O link de assinatura (`/gz/sign/<token>`) e o de verificação (`/gz/verificar/<código>`) vão à
pessoa por e-mail e WhatsApp. Sem `Referrer-Policy: no-referrer`, o endereço inteiro — com o
token — segue como `Referer` para quem a página chamar (fonte, imagem, link clicado).
"""
from odoo.tests import HttpCase, tagged

NAVEGADOR = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/129.0 Mobile Safari/537.36"}
ROBO = {"User-Agent": "WhatsApp/2.23.20.0"}


@tagged("post_install", "-at_install", "gz_sign", "gz_adesao_up", "gz_up_inta1")
class TestSemReferer(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.pedido = cls.env["gz.sign.request"].create({
            "documento": b"JVBERi0xLjQK",   # PDF mínimo em base64
            "documento_nome": "termo.pdf",
            "assunto": "Termo (teste do Referer)",
            "signatario_ids": [(0, 0, {"nome": "Maria Referer", "email": "maria.ref@example.com"})],
        })
        cls.signatario = cls.pedido.signatario_ids[0]

    def _token(self):
        self.pedido.action_enviar()
        return self.signatario._gz_gerar_token()

    def _sem_referer(self, resposta, rotulo):
        self.assertEqual(resposta.headers.get("Referrer-Policy"), "no-referrer", rotulo)

    def test_paginas_com_token_sem_referer(self):
        token = self._token()
        abrir = self.url_open("/gz/sign/%s" % token, headers=NAVEGADOR)
        self.assertEqual(abrir.status_code, 200)
        self.assertIn("Maria Referer", abrir.text, "controle: é a tela de assinatura de verdade")
        self._sem_referer(abrir, "tela de assinatura")
        self._sem_referer(self.url_open("/gz/sign/%s" % token, headers=ROBO), "prévia do robô")
        documento = self.url_open("/gz/sign/%s/documento" % token, headers=NAVEGADOR)
        self.assertEqual(documento.headers.get("Content-Type"), "application/pdf")
        self._sem_referer(documento, "PDF")
        recusa = self.url_open("/gz/sign/%s/recusar" % token, data={"motivo": ""},
                               headers=NAVEGADOR, method="POST")
        self._sem_referer(recusa, "recusar (sem motivo: volta à tela)")
        assinar = self.url_open("/gz/sign/%s/assinar" % token, data={}, headers=NAVEGADOR,
                                method="POST")
        self._sem_referer(assinar, "assinar (sem assinatura: volta à tela)")
        self._sem_referer(self.url_open("/gz/sign/token-que-nao-existe", headers=NAVEGADOR),
                          "link que não vale (404 explicativo)")

    def test_verificacao_sem_referer(self):
        codigo = self.pedido.codigo_verificacao or "CODIGOINEXISTENTE"
        for caminho in ("/gz/verificar", "/gz/verificar/%s" % codigo):
            self._sem_referer(self.url_open(caminho, headers=NAVEGADOR), caminho)
        self._sem_referer(self.url_open("/gz/verificar/%s/arquivo" % codigo, data={},
                                        headers=NAVEGADOR, method="POST"), "conferir arquivo")
