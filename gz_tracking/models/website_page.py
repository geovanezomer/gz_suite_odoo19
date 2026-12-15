# -*- coding: utf-8 -*-
"""Cache de página do site sem dado de visitante (A18b, conselho do autoatendimento, 15/10/2026).

O Odoo 19 guarda o HTML de uma `website.page` pedida por visitante anônimo (GET, sem parâmetro)
e o serve a TODOS por até uma hora (`website.page._get_response`, `addons/website/models/
website_page.py`). O cabeçalho do rastreamento (`gz_trk_layout`) entra nesse HTML com o que é só
de uma visita: os eventos guardados na sessão (que levam e-mail e telefone para o GTM) e a
correspondência avançada do Pixel. Sem esta guarda, o próximo visitante recebia os dados do
anterior — e, se o primeiro fosse um robô, a página ficava sem rastreador para todos.

Os dois ganchos que o próprio `website.page` oferece para isso:
* `_allow_to_use_cache(request)`: a página desta visita sairia diferente da de todos (eventos na
  sessão, robô, visitante conhecido com a correspondência ligada — `gz.tracking.
  _gz_visita_pessoal`) → é montada na hora: nem lida do cache, nem gravada nele;
* `_allow_cache_insertion(layout)`: a página montada levou dado do visitante ou saiu sem
  rastreador por ser robô (`gz.tracking._gz_marcar_pagina_pessoal`) → não entra no cache.
"""
from odoo import api, models


class WebsitePage(models.Model):
    _inherit = "website.page"

    @api.model
    def _allow_to_use_cache(self, request):
        return (super()._allow_to_use_cache(request)
                and not self.env["gz.tracking"]._gz_visita_pessoal())

    @api.model
    def _allow_cache_insertion(self, layout):
        if self.env["gz.tracking"]._gz_pagina_pessoal():
            return False
        return super()._allow_cache_insertion(layout)
