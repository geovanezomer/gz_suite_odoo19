# -*- coding: utf-8 -*-
"""FN2 (21/10/2026, pacote 2110b): a prévia do link do documento assinado.

A mensagem do WhatsApp com a cópia do termo (`/gz/sign/<token>/documento`) mostrava no cartão da
prévia "Page Not Found | <site>". A rota não tratava o robô de prévia, ao contrário da tela de
assinatura: o robô consultava o token — e o provedor busca o link NO ENVIO da fila, quando o token
novo ainda não foi gravado (404 do site); com o token já gravado, recebia o PDF e a trilha
registrava "baixado" (evidência falsa: o robô não é a pessoa).

Agora o robô (o mesmo `_gz_robo()` da tela de assinatura: agente de prévia, agente vazio, HEAD)
recebe uma página neutra, status 200, com título e metas Open Graph próprios, sem consultar o
token, sem dado do documento e sem registro. A pessoa continua recebendo o PDF como antes. As
páginas do link inválido (404) e vencido (410) têm título que faz sentido.

Vermelhos contra a `m2`. Rodar: --test-tags gz_up_fn2
"""
import base64
import html
import re
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged

from .test_m1_autenticacao_previa import NAVEGADOR, CasoPrevia

#: User-Agents reais dos robôs de prévia (e o agente vazio, que também é robô).
ROBOS = {
    "whatsapp": "WhatsApp/2.23.20.0 A",
    "facebook": "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
    "telegram": "TelegramBot (like TwitterBot)",
    "slack": "Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)",
    "node": "node",
    "vazio": "",
}
TITULO_PDF = "Documento assinado — cópia em PDF"
DESCRICAO_PDF = "Abra o link no navegador para baixar a sua cópia."
TITULO_ASSINAR = "Documento para assinatura"
NAO_ENCONTRADA = "Page Not Found"


def _titulo(resposta):
    achado = re.search(r"<title>(.*?)</title>", resposta.text, re.S)
    return html.unescape(achado.group(1).strip()) if achado else None


def _meta(resposta, propriedade):
    achado = re.search(r'<meta property="%s" content="([^"]*)"' % re.escape(propriedade),
                       resposta.text)
    return html.unescape(achado.group(1)) if achado else None


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fn2")
class TestPreviaDoLinkDoDocumento(HttpCase, CasoPrevia):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.codigo_exigir", False)
        icp.set_param("gz_sign.documento_assinado_dias", False)     # o padrão: 30

    def _assinado(self, dias=0):
        pedido = self._pedido_previo()
        signatario = pedido.signatario_ids
        signatario._gz_registrar_assinatura(aceite="Ana Autoatendimento", ip="10.9.9.9")
        self.assertEqual(pedido.state, "assinado")
        self.assertTrue(pedido.documento_assinado, "premissa: o PDF final existe")
        if dias:
            signatario.sudo().data_assinatura = fields.Datetime.now() - timedelta(days=dias)
        token = signatario.sudo()._gz_gerar_token()
        self.env.flush_all()
        return pedido, token

    def _trilha(self, pedido):
        self.env.invalidate_all()
        return self.env["gz.sign.log"].sudo().search([("request_id", "=", pedido.id)])

    def _abrir(self, caminho, agente, metodo="GET"):
        return self.url_open(caminho, headers={"User-Agent": agente}, method=metodo,
                             allow_redirects=False)

    def _confere_previa_neutra(self, resposta, pedido):
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("text/html", resposta.headers.get("Content-Type", ""))
        self.assertNotIn(b"%PDF", resposta.content, "o robô nunca recebe o PDF")
        self.assertTrue((_titulo(resposta) or "").startswith(TITULO_PDF), _titulo(resposta))
        self.assertNotIn(NAO_ENCONTRADA, resposta.text)
        self.assertTrue((_meta(resposta, "og:title") or "").startswith(TITULO_PDF),
                        _meta(resposta, "og:title"))
        self.assertEqual(_meta(resposta, "og:description"), DESCRICAO_PDF)
        for dado in (pedido.name, pedido.assunto, pedido.documento_nome,
                     pedido.documento_assinado_nome, "Ana Autoatendimento",
                     pedido.codigo_verificacao):
            if dado:
                self.assertNotIn(dado, resposta.text, "a prévia não mostra dado do documento")

    # ── vermelhos ────────────────────────────────────────────────────
    def test_robos_de_previa_recebem_pagina_neutra_sem_trilha(self):
        pedido, token = self._assinado()
        antes = self._trilha(pedido)
        for nome, agente in ROBOS.items():
            with self.subTest(robo=nome):
                resposta = self._abrir("/gz/sign/%s/documento" % token, agente)
                self._confere_previa_neutra(resposta, pedido)
        depois = self._trilha(pedido)
        self.assertEqual(depois, antes, "o robô não registra nada na trilha")
        self.assertFalse(depois.filtered(lambda l: l.acao == "baixado"))

    def test_head_nao_baixa_nem_registra(self):
        pedido, token = self._assinado()
        antes = self._trilha(pedido)
        resposta = self._abrir("/gz/sign/%s/documento" % token, NAVEGADOR, metodo="HEAD")
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("text/html", resposta.headers.get("Content-Type", ""))
        self.assertNotIn("attachment", resposta.headers.get("Content-Disposition", ""))
        self.assertEqual(self._trilha(pedido), antes, "HEAD não registra \"baixado\"")

    def test_robo_nao_consulta_o_token(self):
        """A prévia vem antes de qualquer consulta: o token gravado ou não (o provedor busca o
        link no envio, antes do commit da fila), inválido ou vencido — a mesma página."""
        pedido, token = self._assinado()
        Signatario = type(self.env["gz.sign.signer"])
        with patch.object(Signatario, "_gz_por_token",
                          side_effect=AssertionError("o robô consultou o token")):
            for caminho in ("/gz/sign/%s/documento" % token,
                            "/gz/sign/%s/documento" % ("x" * 43)):
                with self.subTest(caminho=caminho[:20]):
                    self._confere_previa_neutra(
                        self._abrir(caminho, ROBOS["whatsapp"]), pedido)
        self.assertFalse(self._trilha(pedido).filtered(lambda l: l.acao == "baixado"))

    def test_link_invalido_tem_pagina_e_titulo(self):
        pedido, token = self._assinado()
        resposta = self._abrir("/gz/sign/%s/documento" % ("y" * 43), NAVEGADOR)
        self.assertEqual(resposta.status_code, 404)
        self.assertNotIn(NAO_ENCONTRADA, resposta.text)
        self.assertTrue((_titulo(resposta) or "").startswith("Cópia do documento"),
                        _titulo(resposta))
        self.assertIn("Este link não vale mais", resposta.text)
        self.assertIn("Não é possível baixar o documento", resposta.text)

    def test_pedido_cancelado_tem_pagina_e_titulo(self):
        pedido = self._pedido_previo()
        token = pedido.signatario_ids.sudo()._gz_gerar_token()
        pedido.sudo().write({"state": "cancelado", "motivo_cancelamento": False})
        self.env.flush_all()
        resposta = self._abrir("/gz/sign/%s/documento" % token, NAVEGADOR)
        self.assertEqual(resposta.status_code, 404)
        self.assertNotIn(b"%PDF", resposta.content)
        self.assertNotIn(NAO_ENCONTRADA, resposta.text)
        self.assertTrue((_titulo(resposta) or "").startswith("Cópia do documento"))
        self.assertIn("Este documento foi cancelado", resposta.text)

    def test_link_vencido_tem_titulo(self):
        pedido, token = self._assinado(dias=31)
        for caminho in ("/gz/sign/%s/documento" % token, "/gz/sign/%s" % token):
            with self.subTest(caminho=caminho[-10:]):
                resposta = self._abrir(caminho, NAVEGADOR)
                self.assertEqual(resposta.status_code, 410)
                self.assertTrue((_titulo(resposta) or "").startswith("Cópia do documento"),
                                _titulo(resposta))
                self.assertIn("Este link venceu", resposta.text)

    def test_previa_da_tela_de_assinatura_tem_titulo(self):
        pedido = self._pedido_previo()
        token = pedido.signatario_ids.sudo()._gz_gerar_token()
        self.env.flush_all()
        for nome in ("whatsapp", "facebook", "telegram", "slack", "vazio"):
            with self.subTest(robo=nome):
                resposta = self._abrir("/gz/sign/%s" % token, ROBOS[nome])
                self.assertEqual(resposta.status_code, 200)
                self.assertTrue((_titulo(resposta) or "").startswith(TITULO_ASSINAR),
                                _titulo(resposta))
                self.assertTrue((_meta(resposta, "og:title") or "").startswith(TITULO_ASSINAR))
                self.assertEqual(_meta(resposta, "og:description"),
                                 "Abra o link no navegador para ler e assinar.")
                self.assertNotIn("Ana Autoatendimento", resposta.text)
                self.assertNotIn(pedido.assunto, resposta.text)
        signatario = pedido.signatario_ids
        signatario.invalidate_recordset()
        self.assertEqual(signatario.state, "pendente", "o robô não marca \"visualizado\"")

    # ── guardas (passam na m2): a pessoa, como antes ─────────────────
    def test_navegador_recebe_o_pdf_e_o_registro_como_antes(self):
        pedido, token = self._assinado()
        resposta = self._abrir("/gz/sign/%s/documento" % token, NAVEGADOR)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.headers.get("Content-Type"), "application/pdf")
        self.assertIn("attachment", resposta.headers.get("Content-Disposition", ""))
        self.assertEqual(resposta.content, base64.b64decode(pedido.documento_assinado))
        baixados = self._trilha(pedido).filtered(lambda l: l.acao == "baixado")
        self.assertEqual(len(baixados), 1)
        self.assertIn("pelo link de quem assinou", baixados.notas or "")

    def test_navegador_antes_de_assinar_abre_o_original(self):
        pedido = self._pedido_previo()
        signatario = pedido.signatario_ids
        token = signatario.sudo()._gz_gerar_token()
        self.env.flush_all()
        resposta = self._abrir("/gz/sign/%s/documento" % token, NAVEGADOR)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.content, base64.b64decode(pedido.documento))
        self.assertIn("inline", resposta.headers.get("Content-Disposition", ""))
        signatario.invalidate_recordset()
        self.assertTrue(signatario.documento_aberto)
        self.assertTrue(self._trilha(pedido).filtered(lambda l: l.acao == "baixado"))
