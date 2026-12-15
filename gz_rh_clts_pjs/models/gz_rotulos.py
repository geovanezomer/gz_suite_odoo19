# -*- coding: utf-8 -*-
"""Nome de exibição dos modelos sem campo `name` (26/09/2026).

Sem isto o Odoo mostrava o nome TÉCNICO ("modelo,id") em todo campo
que apontava para o registro, no breadcrumb e no chatter.
"""
from odoo import api, models

from odoo.addons.gz_base.rotulo import gz_rotulo


class GzRotuloGzBancoHorasMov(models.Model):
    _inherit = "gz.banco.horas.mov"

    @api.depends("employee_id", "data", "horas")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["employee_id", "data", ('horas', '%s h')])


class GzRotuloGzHoleriteRubrica(models.Model):
    _inherit = "gz.holerite.rubrica"

    @api.depends("codigo", "descricao")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["codigo", "descricao"])


class GzRotuloGzPontoBatida(models.Model):
    _inherit = "gz.ponto.batida"

    @api.depends("employee_id", "data", "hora")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["employee_id", "data", ('hora', 'hora')])


class GzRotuloGzRepasseAcrescimo(models.Model):
    _inherit = "gz.repasse.acrescimo"

    @api.depends("descricao", "tipo")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["descricao", "tipo"])


class GzRotuloGzRepasseDesconto(models.Model):
    _inherit = "gz.repasse.desconto"

    @api.depends("descricao", "tipo")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["descricao", "tipo"])


class GzRotuloGzRhFolhaAcrescimo(models.Model):
    _inherit = "gz.rh.folha.acrescimo"

    @api.depends("descricao", "tipo")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["descricao", "tipo"])


class GzRotuloGzRhFolhaDesconto(models.Model):
    _inherit = "gz.rh.folha.desconto"

    @api.depends("descricao", "tipo")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["descricao", "tipo"])
