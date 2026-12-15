# -*- coding: utf-8 -*-
"""Nome de exibição dos modelos sem campo `name` (26/09/2026).

Sem isto o Odoo mostrava o nome TÉCNICO ("modelo,id") em todo campo
que apontava para o registro, no breadcrumb e no chatter.
"""
from odoo import api, models

from odoo.addons.gz_base.rotulo import gz_rotulo


class GzRotuloAiSession(models.Model):
    _inherit = "ai.session"

    @api.depends("client_name", "user_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["client_name", "user_id"], prefixo="Sessão MCP")
