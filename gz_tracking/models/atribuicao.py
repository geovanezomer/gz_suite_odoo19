# -*- coding: utf-8 -*-
"""De onde veio: o molde que o lead e o pedido herdam.

O Odoo já grava campanha, origem e mídia (utm.mixin). Este molde
completa com o que ele não guarda: os identificadores de CLIQUE do Meta e
do Google (que ligam a venda ao anúncio exato), conteúdo e termo da UTM, a
página de entrada, o site de origem, e o PRIMEIRO toque — quem trouxe o
visitante pela primeira vez, que costuma ser outra campanha que a última.
"""
from datetime import datetime

from odoo import api, fields, models
from odoo.http import request


def _resumo(toque):
    if not toque:
        return False
    partes = [toque.get(k) for k in ("s", "m", "c") if toque.get(k)]
    if not partes:
        partes = ["anúncio Meta" if toque.get("fb") else
                  "anúncio Google" if toque.get("g") else
                  ("indicação: %s" % toque["r"]) if toque.get("r") else "direto"]
    quando = toque.get("ts")
    if quando:
        partes.append(datetime.fromtimestamp(quando).strftime("%d/%m/%Y"))
    return " / ".join(partes)


class GzTrackingAtribuicaoMixin(models.AbstractModel):
    _name = "gz.tracking.atribuicao.mixin"
    _description = "Rastreamento: origem do visitante"

    gz_trk_fbclid = fields.Char("Clique do Meta (fbclid)", copy=False)
    gz_trk_fbc = fields.Char("Cookie de clique do Meta (fbc)", copy=False)
    gz_trk_fbp = fields.Char("Cookie do navegador (fbp)", copy=False)
    gz_trk_gclid = fields.Char("Clique do Google (gclid)", copy=False)
    gz_trk_utm_content = fields.Char("Conteúdo (utm_content)", copy=False)
    gz_trk_utm_term = fields.Char("Termo (utm_term)", copy=False)
    gz_trk_landing = fields.Char("Página de entrada", copy=False)
    gz_trk_referrer = fields.Char("Site de origem", copy=False)
    gz_trk_primeiro_toque = fields.Char(
        "Primeiro contato", copy=False,
        help="Quem trouxe o visitante pela PRIMEIRA vez (até 90 dias antes).")
    gz_trk_ultimo_toque = fields.Char(
        "Último contato", copy=False,
        help="A origem da visita em que ele converteu.")

    @api.model
    def _gz_trk_valores_atribuicao(self):
        # Só em requisição do SITE: lead ou pedido criado pela equipe no
        # Odoo herdaria a origem do NAVEGADOR DO FUNCIONÁRIO.
        # `not request` PRIMEIRO: fora de uma requisição (e-mail que cria
        # lead, rotina, importação) o `request` é um proxy vazio, e QUALQUER
        # getattr nele levanta RuntimeError — que o default do getattr não
        # captura (27/09/2026: 17 testes e a criação de lead por e-mail).
        if not request or not getattr(request, "website", None) \
                or not getattr(request, "httprequest", None):
            return {}
        Trk = self.env["gz.tracking"]
        cookies = request.httprequest.cookies
        atr = Trk._gz_atribuicao_cookie(cookies)
        primeiro, ultimo = atr.get("f") or {}, atr.get("l") or atr.get("f") or {}
        valores = {
            "gz_trk_fbclid": ultimo.get("fb") or primeiro.get("fb"),
            "gz_trk_gclid": ultimo.get("g") or primeiro.get("g"),
            "gz_trk_utm_content": ultimo.get("ct"),
            "gz_trk_utm_term": ultimo.get("t"),
            "gz_trk_landing": (ultimo.get("lp") or primeiro.get("lp") or "")[:250] or False,
            "gz_trk_referrer": ultimo.get("r") or primeiro.get("r"),
            "gz_trk_primeiro_toque": _resumo(primeiro),
            "gz_trk_ultimo_toque": _resumo(ultimo),
            "gz_trk_fbp": cookies.get("_fbp"),
            "gz_trk_fbc": Trk._gz_contexto().get("fbc"),
        }
        return {k: v for k, v in valores.items() if v}

    @api.model_create_multi
    def create(self, vals_list):
        atribuicao = self._gz_trk_valores_atribuicao()
        if atribuicao:
            for vals in vals_list:
                for campo, valor in atribuicao.items():
                    vals.setdefault(campo, valor)
        return super().create(vals_list)
