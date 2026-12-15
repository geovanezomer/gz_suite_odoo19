# -*- coding: utf-8 -*-
"""Obra 2811 (F3.3, ENG-2): o "Imprimir e anexar o termo assinado" virou UM bloco QWeb
(`gz_portal_recepcao.bloco_papel`), com o código da folha dentro. As duas views que punham o código
por xpath (`saida_termo_o4b`, `contrato_acompanhar_o4b`) saíram do XML.

`pre-` e não `post-`: no -u, o Odoo regrava `saida_termo`/`contrato_acompanhar` e valida o arch
COMBINADO com as filhas que já estão no banco (as do próprio módulo contam como carregadas,
`ir_ui_view._filter_loaded_views`); a filha antiga procura `input[@id='gz-saida-arquivo']`, que agora
mora no bloco, e o -u abortaria ("Element ... cannot be located in parent view"). Apaga as duas views
e o xmlid delas (o mesmo padrão do `gz_addons/migrations/19.0.21.8.3/pre-migrate.py`). Idempotente:
sem as views, não faz nada. Toda view deste módulo nasce de arquivo."""
import logging

_logger = logging.getLogger(__name__)

VIEWS = ("saida_termo_o4b", "contrato_acompanhar_o4b")


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        SELECT res_id, name FROM ir_model_data
         WHERE module = 'gz_portal_recepcao' AND model = 'ir.ui.view' AND name IN %s""",
               (VIEWS,))
    achadas = cr.fetchall()
    if not achadas:
        return
    ids = tuple(res_id for res_id, _nome in achadas)
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'gz_portal_recepcao' AND model = 'ir.ui.view' AND name IN %s""", (VIEWS,))
    cr.execute("DELETE FROM ir_ui_view WHERE id IN %s", (ids,))
    _logger.info("obra 2811 (F3.3): %s view(s) do código da folha por xpath apagada(s) (%s): o "
                 "código mora no bloco_papel", cr.rowcount, ", ".join(n for _i, n in achadas))
