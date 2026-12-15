# -*- coding: utf-8 -*-
from odoo import fields, models


class Cid10(models.Model):
    _name = "gz.clinica.cid10"
    _description = "CID-10 — Classificação Internacional de Doenças"
    _order = "codigo"
    _rec_name = "display_name_cid"

    codigo = fields.Char("Código", required=True, index=True)
    descricao = fields.Char("Descrição", required=True)
    capitulo = fields.Char("Capítulo")
    display_name_cid = fields.Char(compute="_compute_display_name_cid", store=True)

    _codigo_uniq = models.Constraint(
        "unique(codigo)",
        "Já existe um código CID-10 igual a este.",
    )

    def _compute_display_name_cid(self):
        for rec in self:
            rec.display_name_cid = f"{rec.codigo} - {rec.descricao}"
