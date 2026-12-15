# -*- coding: utf-8 -*-
from odoo import fields, models


class Consultorio(models.Model):
    _name = "gz.clinica.consultorio"
    _description = "Consultório / Sala de Atendimento"
    _order = "name"

    name = fields.Char("Nome/Número", required=True)
    tipo = fields.Selection(
        [
            ("medico", "Médico"),
            ("odontologico", "Odontológico"),
            ("triagem", "Triagem"),
            ("outro", "Outro"),
        ],
        string="Tipo",
        default="medico",
        required=True,
    )
    andar = fields.Char("Andar/Localização")
    active = fields.Boolean(default=True)
    profissional_ids = fields.One2many(
        "gz.clinica.profissional", "consultorio_id", string="Profissionais"
    )
