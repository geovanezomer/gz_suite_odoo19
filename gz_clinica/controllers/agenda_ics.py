# -*- coding: utf-8 -*-
"""Rota pública do .ics da consulta (tarefa T7, decisao_admin §3.8).

`/gz/agenda/<int:consulta_id>/<string:token>/consulta.ics`, só GET.

O que protege: o token é o HMAC da consulta com o `database.secret`
(`consulta._gz_agenda_token()`, `odoo/tools/misc.py:1781`), conferido em
tempo constante. Token errado, consulta inexistente ou filial com os links
desligados → 404, sem dizer qual dos três. O arquivo leva só horário,
unidade e endereço (`consulta._gz_agenda_dados()`): nada clínico, porque
link de agenda se encaminha. Registrada em `ROTAS_PUBLICAS_JUSTIFICADAS`
(`gz_addons/tests/test_padroes.py`).

Controller fino: o conteúdo é do modelo (`consulta_espelho.py`).
"""
from odoo import http
from odoo.http import content_disposition, request
from odoo.tools import consteq


class GzAgendaIcs(http.Controller):

    @http.route("/gz/agenda/<int:consulta_id>/<string:token>/consulta.ics",
                type="http", auth="public", methods=["GET"], sitemap=False)
    def gz_agenda_ics(self, consulta_id, token, **kw):
        consulta = request.env["gz.clinica.consulta"].sudo().browse(consulta_id).exists()
        # Bytes nos dois lados: `consteq` recusa str com caractere não ASCII,
        # e o token vem da URL.
        if (not consulta
                or not consulta.company_id.gz_agenda_links_paciente
                or not consteq(consulta._gz_agenda_token().encode(),
                               (token or "").encode())):
            raise request.not_found()
        corpo = consulta._gz_agenda_ics().encode("utf-8")
        return request.make_response(corpo, headers=[
            ("Content-Type", "text/calendar; charset=utf-8"),
            ("Content-Disposition", content_disposition("consulta.ics")),
            ("Cache-Control", "no-store"),
            ("X-Robots-Tag", "noindex, nofollow"),
        ])
