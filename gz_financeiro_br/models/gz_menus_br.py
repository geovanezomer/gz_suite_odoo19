# -*- coding: utf-8 -*-
"""
Método chamado pelo <function> de data/gz_menus_hook.xml.

Precisa viver num modelo para ser invocável pelo XML de dados; o mapa em
si continua em ``hooks.py``, que é onde faz sentido procurá-lo.
"""
from odoo import api, models

from ..hooks import renomear_menus


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def gz_aplicar_nomes_br(self):
        """Aplica o vocabulário brasileiro aos menus do financeiro.

        Chamado a cada carga do módulo. Também pode ser chamado à mão:

            env['ir.ui.menu'].gz_aplicar_nomes_br()
        """
        return renomear_menus(self.env)
