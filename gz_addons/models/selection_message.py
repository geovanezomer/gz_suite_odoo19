# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import fields, models


class SelectionMessage(models.Model):
    """ Message Templates """
    _name = 'selection.message'
    _description = 'Selection Message'

    name = fields.Char(string="Nome",
                       help="Nome do modelo de mensagem")
    message = fields.Text(string="Mensagem", required=True,
                          help="A mensagem a ser enviada")
