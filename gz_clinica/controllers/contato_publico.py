# -*- coding: utf-8 -*-
"""A página pública da troca de contato (obra 0811, lote N1a — PLANO §3.2, CD-1).

A pessoa digita o código no PRÓPRIO aparelho (o veto `codigo_digitado_pela_recepcao`): a mensagem
ao contato novo leva o link e o código; o link abre esta página, que pede o código.

* **GET nunca confirma nada** (a prévia do WhatsApp abre o link): só mostra o formulário.
* **POST** (CSRF) confere o código — `gz.clinica.contato.troca._gz_confirmar_por_link`, que conta a
  tentativa antes de comparar e nunca levanta por código errado.
* **Neutra:** link inválido, vencido ou já usado → "Este link não vale mais. Peça um novo na
  recepção." A página não traz nome, CPF nem contato — só o nome da unidade.
* **Cabeçalhos:** CSP sem nada inline, `no-store`, `no-referrer` (o token está na URL),
  `noindex`, sem moldura. Layout próprio (sem `website.layout`: sem rastreador do site).
"""
from odoo import http
from odoo.http import request

CSP = ("default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
       "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
CABECALHOS = (
    ("Content-Security-Policy", CSP),
    ("Cache-Control", "no-store, max-age=0"),
    ("Pragma", "no-cache"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Robots-Tag", "noindex, nofollow, noarchive"),
    ("X-Frame-Options", "DENY"),
    ("X-Content-Type-Options", "nosniff"),
)
TEMPLATE = "gz_clinica.contato_confirmar_pagina"


class GzContatoPublico(http.Controller):

    @http.route("/contato/confirmar/<string:token>", type="http", auth="public",
                methods=["GET", "POST"], csrf=True, website=False, sitemap=False)
    def gz_contato_confirmar(self, token, codigo="", acao="", **_kw):
        # os métodos da troca acham o registro pelo HMAC do token e só então elevam (`sudo`)
        Troca = request.env["gz.clinica.contato.troca"]
        if request.httprequest.method != "POST":
            situacao = Troca._gz_link_situacao(token)
            if not situacao["valido"]:
                return self._gz_pagina("neutro")
            if situacao["confirmado"]:
                return self._gz_pagina("pronto", situacao)
            return self._gz_pagina("formulario", situacao)
        if acao == "nao_pedi":
            Troca._gz_recusar_por_link(token)
            return self._gz_pagina("nao_pedi")
        resultado = Troca._gz_confirmar_por_link(token, codigo or "")
        situacao = {"canal": resultado.get("canal"), "unidade": resultado.get("unidade")}
        if resultado["ok"]:
            return self._gz_pagina("pronto", situacao)
        if resultado["erro"] == "codigo":
            return self._gz_pagina("formulario", situacao, erro="codigo",
                                   restam=resultado["restam"])
        if resultado["erro"] == "tentativas":
            return self._gz_pagina("tentativas", situacao)
        return self._gz_pagina("neutro")

    @staticmethod
    def _gz_pagina(estado, situacao=None, erro="", restam=0):
        situacao = situacao or {}
        resposta = request.render(TEMPLATE, {
            "estado": estado, "canal": situacao.get("canal") or "celular",
            "unidade": situacao.get("unidade") or "", "erro": erro, "restam": restam,
        })
        for nome, valor in CABECALHOS:
            resposta.headers[nome] = valor
        return resposta
