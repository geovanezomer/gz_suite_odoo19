# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

from odoo import http
from odoo.http import request


class WlTrackingController(http.Controller):
    """Recebe o clique num link rastreado, registra e redireciona pro
    destino original. Rota pública — o destinatário nunca faz login."""

    @http.route("/wl/track/<string:token>", type="http", auth="public", website=False)
    def track_link(self, token, **kwargs):
        tracking = request.env["wl.link.tracking"].sudo().search(
            [("token", "=", token)], limit=1
        )
        if not tracking:
            return request.not_found()

        tracking.register_click(
            referrer=request.httprequest.referrer or "",
            user_agent=request.httprequest.headers.get("User-Agent", ""),
        )
        return request.redirect(tracking.original_url, code=302)
