# -*- coding: utf-8 -*-
"""FR13 (24/10/2026): a resposta à pergunta de segunda-feira ("Você enviou o relatório de novos
associados à cooperativa…?"), na cadeia LINEAR dos controladores (herda a FR8; os seguintes herdam
este).

POST com o token do Odoo (CSRF), pela porta única, para a unidade da SESSÃO; a resposta só
ESCOLHE entre as três do servidor. Sem pergunta hoje (ou resposta forjada): volta à área, nada
gravado. V4 (09/11) tirou a pergunta; V15 (dono, 10/11 13:03: "se tem, mantenha") a trouxe de
volta — ao lado do "Já enviou?" dos relatórios baixados (`/relatorio/enviou`) e dos lembretes."""
from odoo import http
from odoo.http import request

from .area import AREA, porta
from .fr8 import GzRecepcaoFR8Ctl


class GzRecepcaoFR13Ctl(GzRecepcaoFR8Ctl):

    @http.route(AREA + "/envio_semana", type="http", auth="user", website=False, sitemap=False,
                methods=["POST"])
    @porta()
    def gz_rc_envio_semana(self, ator, resposta=None, **kw):
        env = self._gz_ambiente(ator)
        resposta = resposta if isinstance(resposta, str) else ""
        if not env["gz.recepcao.envio.semana"]._gz_responder(ator.unidade, resposta):
            return request.redirect(AREA, code=303)
        self._gz_log()._gz_registrar("respondeu_envio", empresa=ator.unidade, campo=resposta)
        return request.redirect(AREA + "?aviso=envio_respondido", code=303)
