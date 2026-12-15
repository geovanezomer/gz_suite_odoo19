# -*- coding: utf-8 -*-
from odoo import fields, models


class Procedimento(models.Model):
    _name = "gz.clinica.procedimento"
    _description = "Procedimento Clínico/Odontológico"
    _order = "name"

    name = fields.Char("Procedimento", required=True)
    codigo_tuss = fields.Char("Código TUSS/CBHPM")
    tipo = fields.Selection(
        [("medico", "Médico"), ("odontologico", "Odontológico")],
        string="Tipo",
        default="medico",
    )
    valor = fields.Monetary("Valor")
    currency_id = fields.Many2one(
        "res.currency", default=lambda self: self.env.company.currency_id
    )
    product_id = fields.Many2one(
        "product.product",
        string="Produto/Serviço Relacionado",
        help="Produto do Odoo usado para faturar este procedimento.",
    )
    descricao = fields.Text("Descrição")
    active = fields.Boolean(default=True)
