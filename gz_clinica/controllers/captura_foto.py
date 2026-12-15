# -*- coding: utf-8 -*-
"""Controller para captura de foto via webcam.

Abre uma página HTML com getUserMedia (Web API padrão dos browsers)
que ativa a câmera, permite tirar a foto e envia o resultado em
base64 para um endpoint que salva no campo image_1920 do contato.

Usa type="http" (não type="jsonrpc") para ter controle total sobre o
formato de request/response e evitar depender do envelope JSON-RPC
do Odoo, o que facilita debugar problemas de rede.

Requer HTTPS em produção — browsers modernos só liberam getUserMedia
em conexões seguras. Em localhost funciona sem HTTPS.
"""
import json

from odoo import http
from odoo.http import request


class CapturaFotoController(http.Controller):

    @http.route("/clinica/capturar-foto/<int:partner_id>",
                type="http", auth="user", website=False)
    def pagina_captura(self, partner_id, **kwargs):
        """Serve a página HTML com a interface da webcam."""
        partner = request.env["res.partner"].browse(partner_id)
        if not partner.exists():
            return request.make_response("Contato não encontrado.", status=404)

        return request.render(
            "gz_clinica.captura_foto_template",
            {
                "partner_id": partner.id,
                "partner_name": partner.name or "Contato",
            },
        )

    @http.route("/clinica/salvar-foto/<int:partner_id>",
                type="http", auth="user", methods=["POST"], csrf=False)
    def salvar_foto(self, partner_id, **kwargs):
        """Recebe a foto em base64 (JSON puro, sem envelope JSON-RPC)
        e salva no image_1920. Retorna JSON simples."""
        try:
            raw_body = request.httprequest.get_data()
            payload = json.loads(raw_body) if raw_body else {}
        except (ValueError, TypeError):
            return self._json_response({"ok": False, "erro": "Corpo da requisição inválido."})

        imagem_data_url = payload.get("image", "")

        if not imagem_data_url or not imagem_data_url.startswith("data:image"):
            return self._json_response({"ok": False, "erro": "Imagem inválida ou ausente."})

        try:
            _, b64 = imagem_data_url.split(",", 1)
        except ValueError:
            return self._json_response({"ok": False, "erro": "Formato de imagem inesperado."})

        partner = request.env["res.partner"].browse(partner_id)
        if not partner.exists():
            return self._json_response({"ok": False, "erro": "Contato não encontrado."})

        try:
            partner.sudo().write({"image_1920": b64})
        except Exception as e:
            return self._json_response({"ok": False, "erro": f"Erro ao salvar: {str(e)}"})

        return self._json_response({"ok": True})

    def _json_response(self, data):
        return request.make_response(
            json.dumps(data),
            headers=[("Content-Type", "application/json")],
        )
