# -*- coding: utf-8 -*-
from odoo import api, models

from .. import hooks


class GzcMigracaoLegado(models.AbstractModel):
    """Entry point for ``<function>`` calls in data files (runs on install and on every update)."""
    _name = 'gzc.migracao.legado'
    _description = 'Reconciliation switch-over helpers'

    @api.model
    def desativar_crons_antigos(self):
        """Old reconciliation crons are ``noupdate``: located by method and deactivated."""
        if not self.env.is_superuser():
            return []
        return hooks.desativar_crons_antigos(self.env)
