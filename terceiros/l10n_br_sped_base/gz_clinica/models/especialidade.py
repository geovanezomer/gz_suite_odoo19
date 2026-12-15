# -*- coding: utf-8 -*-
from odoo import fields, models


class Especialidade(models.Model):
    _name = "gz.clinica.especialidade"
    _description = "Especialidade Médica/Odontológica"
    _order = "name"

    name = fields.Char("Especialidade", required=True)
    tipo = fields.Selection(
        [("medica", "Médica"), ("odontologica", "Odontológica")],
        string="Tipo",
        default="medica",
        required=True,
    )
    codigo = fields.Char("Código", help="Código do conselho (ex: CBO, CFM)")
    active = fields.Boolean(default=True)

    _name_uniq = models.Constraint(
        "unique(name, tipo)",
        "Já existe uma especialidade com este nome para este tipo.",
    )
