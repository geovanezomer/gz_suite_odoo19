# -*- coding: utf-8 -*-
"""Entrada dos eventos do navegador → API de Conversões.

Endereço do PRÓPRIO site: bloqueadores de anúncio barram o Pixel
(connect.facebook.net), não isto. É o que mantém as conversões de quem
bloqueia chegando ao Meta. Público por natureza, então desconfiado:
nomes e parâmetros conhecidos, tamanho e quantidade limitados.
"""
import json
import re
from urllib.parse import urlparse

from odoo import http
from odoo.http import request

from ..models.gz_tracking import PADRAO_META

_NOME_PROPRIO = re.compile(r"^[A-Z][A-Za-z0-9_]{1,39}$")
_ID = re.compile(r"^[A-Za-z0-9._-]{6,80}$")
PARAMS_ACEITOS = {"value", "currency", "content_name", "content_category",
                  "content_ids", "content_type", "search_string", "num_items",
                  "status", "contents"}
LIMITE_SESSAO = 300
#: Conversões que o SERVIDOR emite com os dados reais (e com autoridade).
#: Pela porta do navegador, seriam forjáveis: qualquer um enviaria uma
#: "compra" com valor e inflaria as conversões e o ROAS das campanhas.
SO_DO_SERVIDOR = {"Purchase", "InitiateCheckout", "AddPaymentInfo", "AddToCart",
                  "CompleteRegistration", "PaymentPending", "PaymentFailed"}


class GzTrackingController(http.Controller):

    @http.route("/gz_tracking/e", type="http", auth="public", methods=["POST"],
                csrf=False, website=True, sitemap=False)
    def evento(self, **_kw):
        vazio = request.make_response("", status=204)
        website = request.website
        if not website or not website.gz_trk_ativo or not website._gz_trk_meta_capi_ok():
            return vazio
        corpo = request.httprequest.get_data(cache=False, as_text=True) or ""
        if len(corpo) > 8000:
            return vazio
        try:
            dados = json.loads(corpo)
        except ValueError:
            return vazio
        nome, event_id = str(dados.get("n") or ""), str(dados.get("id") or "")
        if not (nome in PADRAO_META or _NOME_PROPRIO.match(nome)) or not _ID.match(event_id):
            return vazio
        if nome in SO_DO_SERVIDOR:
            return vazio
        # Só do PRÓPRIO site: script de outro domínio não alimenta o Meta.
        origem = request.httprequest.headers.get("Origin") or request.httprequest.headers.get("Referer") or ""
        if origem and urlparse(origem).hostname not in (request.httprequest.host.split(":")[0],):
            return vazio
        contagem = int(request.session.get("gz_trk_n") or 0)
        if contagem >= LIMITE_SESSAO:
            return vazio
        request.session["gz_trk_n"] = contagem + 1
        params = {k: v for k, v in (dados.get("p") or {}).items()
                  if k in PARAMS_ACEITOS and isinstance(v, (str, int, float, list))}
        contexto = request.env["gz.tracking"]._gz_contexto()
        url = str(dados.get("u") or "")[:1000]
        if url.startswith(("http://", "https://")):
            contexto["url"] = url
        request.env["gz.tracking"].sudo()._gz_emitir(
            nome, website=website, custom=params, event_id=event_id,
            contexto=contexto, navegador=False, origem="navegador")
        return vazio
