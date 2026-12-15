# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Endpoint público de entrada no funil. Pensado para ser o destino de
# redirecionamento de um formulário (Site ou página de Evento do Odoo,
# ou um formulário HTML simples apontando pra cá via GET/POST) — decide
# automaticamente qual grupo tem vaga (criando um novo se preciso) e
# manda a pessoa direto pro link de convite do WhatsApp.

import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class WlFunnelController(http.Controller):

    @http.route(
        ['/wl/funil/<string:slug>/entrar'],
        type='http', auth='public', website=False, methods=['GET', 'POST'],
        csrf=False,
    )
    def join_funnel(self, slug, **kwargs):
        env = request.env
        pool = env['wl.group.pool'].sudo().search([
            ('slug', '=', slug), ('active', '=', True),
        ], limit=1)

        if not pool:
            return request.not_found()

        phone = kwargs.get('phone') or kwargs.get('mobile') or ''
        name = kwargs.get('name') or kwargs.get('nome') or ''

        try:
            destination = pool.action_join(phone=phone, name=name)
        except Exception as exc:  # noqa: BLE001 — nunca deve derrubar a página do visitante
            _logger.error(
                'WL Funil: erro ao processar entrada no funil "%s": %s',
                slug, str(exc),
            )
            destination = pool.fallback_url

        if not destination:
            return request.make_response(
                '<html><body style="font-family:sans-serif;text-align:center;'
                'padding:60px;"><h2>Não foi possível concluir sua inscrição '
                'agora</h2><p>Tente novamente em alguns minutos, ou entre em '
                'contato conosco diretamente.</p></body></html>',
                headers=[('Content-Type', 'text/html')],
            )

        return request.redirect(destination, local=False)
