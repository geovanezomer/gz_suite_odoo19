# -*- coding: utf-8 -*-
"""Página de inscrição do evento → ViewContent."""
from odoo.http import request, route

from odoo.addons.website_event.controllers.main import WebsiteEventController


class GzTrackingWebsiteEvent(WebsiteEventController):

    @route()
    def event_register(self, event, **post):
        request.env["gz.tracking"].sudo()._gz_emitir(
            "ViewContent",
            custom={"content_name": event.name, "content_ids": [str(event.id)],
                    "content_category": "Evento", "content_type": "product"},
            ga4={"items": [{"item_id": "evento-%s" % event.id, "item_name": event.name,
                            "item_category": "Evento", "quantity": 1}]},
            origem="event.event,%s" % event.id)
        return super().event_register(event, **post)
