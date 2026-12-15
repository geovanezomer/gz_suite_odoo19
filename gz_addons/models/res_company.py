# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import fields, models


class ResCompany(models.Model):
    """
    Extends the 'res.company' model to include WhatsApp message template.
    """
    _inherit = 'res.company'

    whatsapp_message = fields.Text(string="Modelo de Mensagem",
                                   help="Modelo de mensagem do WhatsApp")
