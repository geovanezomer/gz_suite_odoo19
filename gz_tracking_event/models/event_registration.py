# -*- coding: utf-8 -*-
"""Inscrição feita pelo site → CompleteRegistration (e Lead, se gratuita).

A inscrição PAGA também gera a compra, pela ponte da loja, quando o
pagamento é aprovado — aqui fica a inscrição em si."""
from odoo import api, models
from odoo.http import request

from odoo.addons.gz_tracking.models import normalizacao as norm
from odoo.addons.gz_tracking.models.gz_tracking import site_da_requisicao


class EventRegistration(models.Model):
    _inherit = "event.registration"

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        if site_da_requisicao() and request.httprequest.path.startswith("/event/"):
            registros._gz_trk_inscricao()
        return registros

    def _gz_trk_inscricao(self):
        Trk = self.env["gz.tracking"].sudo()
        site = site_da_requisicao()
        for reg in self:
            preco = reg.event_ticket_id.price if reg.event_ticket_id else 0.0
            moeda = (reg.event_ticket_id.currency_id or site.currency_id).name
            nome, sobrenome = norm.nome_partes(reg.name)
            dados = {"email": reg.email, "telefone": reg.phone, "nome": nome,
                     "sobrenome": sobrenome,
                     "external_id": "p%s" % reg.partner_id.id if reg.partner_id else None}
            custom = {"content_name": reg.event_id.name, "content_ids": [str(reg.event_id.id)],
                      "content_category": "Evento", "value": round(preco, 2), "currency": moeda,
                      "status": "pago" if preco else "gratuito"}
            ga4 = {"method": "evento", "event_name": reg.event_id.name,
                   "value": round(preco, 2), "currency": moeda}
            Trk._gz_emitir("CompleteRegistration", website=site, custom=custom, ga4=ga4,
                           dados=dados, chave="reg%s" % reg.id,
                           origem="event.registration,%s" % reg.id)
            if not preco and site.gz_trk_inscricao_lead:
                Trk._gz_emitir("Lead", website=site, custom=dict(custom, content_category="Inscrição"),
                               ga4={"value": 0, "currency": moeda, "lead_source": "evento"},
                               dados=dados, chave="reg%s" % reg.id,
                               origem="event.registration,%s" % reg.id)
