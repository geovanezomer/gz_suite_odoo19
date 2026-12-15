# -*- coding: utf-8 -*-
"""Remove a Esteira Fiscal do banco.

O arquivo `views/esteira_fiscal_views.xml` saiu do módulo. Só isso não
basta: menu, ação e views continuam gravados, e o menu apareceria na
tela apontando para uma ação que o módulo não declara mais — pior que
menu ausente, porque o operador clica.

`ir.model.data` guarda o vínculo entre o XML e o registro. Apagar por
external id remove os dois lados.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

XMLIDS = [
    "gz_emissao_notas_focus.menu_esteira_fiscal",
    "gz_emissao_notas_focus.action_esteira_fiscal",
    "gz_emissao_notas_focus.view_account_move_esteira_fiscal_list",
    "gz_emissao_notas_focus.view_account_move_esteira_fiscal_search",
]


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    apagados = 0
    # Menu e ação antes das views: a ação referencia as views, e apagar
    # a view primeiro deixaria a ação apontando para o vazio no
    # instante entre uma e outra.
    for xmlid in XMLIDS:
        rec = env.ref(xmlid, raise_if_not_found=False)
        if rec:
            rec.unlink()
            apagados += 1
    _logger.info("gz_emissao_notas_focus 19.0.17.0.0: Esteira Fiscal "
                 "removida (%s registro(s)).", apagados)
