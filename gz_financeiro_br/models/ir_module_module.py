# -*- coding: utf-8 -*-
from odoo import api, models

from ..hooks import aplicar_traducoes


class IrModuleModule(models.Model):
    _inherit = "ir.module.module"

    @api.model
    def _gz_fluxo_aplicar_traducoes(self):
        """Ponto de entrada do <function> em data/traducoes.xml."""
        aplicar_traducoes(self.env)
