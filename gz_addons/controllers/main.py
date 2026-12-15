# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from werkzeug.exceptions import NotFound

from odoo import http
from odoo.addons.website_event.controllers.main import WebsiteEventController
from odoo.http import request


class GzEventSidebarController(WebsiteEventController):
    """Personaliza o fluxo de confirmação de inscrição em eventos.

    Se a personalização "Botão Entrar no Grupo de WhatsApp" estiver ativa
    (Configurações > Geral) e o evento tiver o redirecionamento automático
    + a URL do grupo configurados, redireciona o participante direto para
    o grupo de WhatsApp em vez de mostrar a página de confirmação padrão.
    """

    @http.route()
    def event_registration_success(self, event, registration_ids):
        visitor = request.env['website.visitor']._get_visitor_from_request()
        if not visitor:
            raise NotFound()

        attendees_sudo = request.env['event.registration'].sudo().search([
            ('id', 'in', [str(registration_id) for registration_id in registration_ids.split(',')]),
            ('event_id', '=', event.id),
            ('visitor_id', '=', visitor.id),
        ])

        whatsapp_enabled = request.env['gz.event.config'].sudo().is_enabled(
            'event_whatsapp_button_enabled'
        )
        if (
            whatsapp_enabled
            and event.whatsapp_auto_redirect
            and event.whatsapp_group_url
            and attendees_sudo
        ):
            return request.redirect(event.whatsapp_group_url)

        return request.render(
            'website_event.registration_complete',
            self._get_registration_confirm_values(event, attendees_sudo),
        )
