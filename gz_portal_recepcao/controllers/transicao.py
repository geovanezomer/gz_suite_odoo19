# -*- coding: utf-8 -*-
"""A página por token dos termos (`gz_contratos_clinica`) na transição para a Gestão de Contratos
(`models/transicao_links.py`): quando o link que valeria pertence só a unidades com a chave "Links
por token da página de termos desligados", a resposta é a página "Esta página foi substituída pela
Gestão de Contratos" — sem dado nenhum, `no-store`, sem sessão. Tudo o mais (token inexistente,
revogado, vencido, robô, limite) continua com a resposta de sempre."""
from odoo.http import request

from odoo.addons.gz_contratos_clinica.controllers.termos_publico import GzTermosPublico

from ..models.transicao_links import MARCA_REQUISICAO


class GzTermosPublicoTransicao(GzTermosPublico):

    def _gz_neutro(self, status=404, motivo=None):
        if status == 404 and getattr(request, MARCA_REQUISICAO, False):
            return self._gz_privado(request.render(
                "gz_portal_recepcao.termos_substituida", {}, status=410))
        return super()._gz_neutro(status=status, motivo=motivo)
