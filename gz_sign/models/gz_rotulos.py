# -*- coding: utf-8 -*-
"""Nome de exibição dos modelos sem campo `name` (26/09/2026).

Sem isto o Odoo mostrava o nome TÉCNICO ("modelo,id") em todo campo
que apontava para o registro, no breadcrumb e no chatter.
"""
from odoo import api, models

from odoo.addons.gz_base.rotulo import gz_rotulo


class GzRotuloGzSignLog(models.Model):
    _inherit = "gz.sign.log"

    @api.depends("acao", "nome", "data")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["acao", "nome", "data"])


class GzRotuloGzSignRequestDocumento(models.Model):
    _inherit = "gz.sign.request.documento"

    @api.depends("nome", "arquivo_nome")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["nome", "arquivo_nome"])
