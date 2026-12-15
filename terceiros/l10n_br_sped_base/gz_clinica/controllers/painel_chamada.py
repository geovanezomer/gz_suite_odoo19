# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request


class PainelChamadaController(http.Controller):

    @http.route("/clinica/painel", type="http", auth="public", website=False)
    def painel_chamada(self, **kwargs):
        """Tela pública de chamada — sem login, pensada pra rodar numa
        Smart TV/monitor da recepção. Auto-atualiza via meta refresh."""
        env = request.env(su=True)

        chamados = env["gz.clinica.fila"].search(
            [("estado", "in", ("chamado", "em_atendimento"))],
            order="hora_chamada desc",
            limit=1,
        )
        aguardando = env["gz.clinica.fila"].search(
            [("estado", "=", "aguardando")],
            order="hora_entrada_fila asc",
            limit=8,
        )

        return request.render(
            "gz_clinica.painel_chamada_template",
            {
                "chamado_atual": chamados[:1],
                "proximos": aguardando,
            },
        )
