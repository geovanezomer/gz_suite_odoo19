# -*- coding: utf-8 -*-
from odoo import fields, models


class TipoConsulta(models.Model):
    _name = "gz.clinica.tipo.consulta"
    _description = "Tipo de Consulta"
    _order = "name"

    name = fields.Char("Nome", required=True)
    duracao_padrao = fields.Float("Duração Padrão (min)", default=30.0)
    valor_padrao = fields.Monetary("Valor Padrão")
    currency_id = fields.Many2one(
        "res.currency", default=lambda self: self.env.company.currency_id
    )
    active = fields.Boolean(default=True)
