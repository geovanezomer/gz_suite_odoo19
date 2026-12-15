# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import fields, models


class Website(models.Model):
    """ Inheriting 'website' model to add mobile number."""
    _inherit = 'website'

    mobile_number = fields.Char(string='Número de Celular')
