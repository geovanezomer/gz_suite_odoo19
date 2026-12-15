# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import urllib.parse as urllib
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.gz_telefone import normalizar_telefone


class PortalShare(models.TransientModel):
    """ Inheriting 'portal.share' for adding custom fields."""
    _inherit = 'portal.share'

    share_type = fields.Selection([
        ('mail', 'E-mail'),
        ('whatsapp', 'WhatsApp')], string="Método de Envio", default="mail")
    mobile_number = fields.Char(string="Número de Celular")
    partner_id = fields.Many2one('res.partner', string='Cliente')

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """ Preenche o número de celular do contato selecionado."""
        self.mobile_number = self.partner_id.phone

    def action_send_whatsapp(self):
        """ Redireciona para o WhatsApp Web com os parâmetros necessários."""
        if self.note and self.mobile_number:
            if self.res_model == 'sale.order':
                common_message = ('Você foi convidado a acessar o seguinte '
                                  'Pedido de Venda.')
            elif self.res_model == 'account.move':
                common_message = ('Você foi convidado a acessar a seguinte '
                                  'Fatura.')
            elif self.res_model == 'purchase.order':
                common_message = ('Você foi convidado a acessar o seguinte '
                                  'Pedido de Compra.')
            else:
                common_message = ('Você foi convidado a acessar o seguinte '
                                  'Documento.')
            readable_message = self.note + '\n' + common_message
            message_string = (urllib.quote(self.note) + '%0a' +
                              urllib.quote(common_message) + '%0a' +
                              urllib.quote(self.share_link))
            mobile_number = normalizar_telefone(self.mobile_number)
            if not mobile_number:
                raise UserError(_(
                    'O número informado (%s) não forma um telefone válido '
                    'para o WhatsApp.'
                ) % self.mobile_number)
            related_record = self.env[self.res_model].search([
                ('id', '=', int(self.res_id))])
            related_record.message_post(body=readable_message)
            return {
                'type': 'ir.actions.act_url',
                'url': "https://api.whatsapp.com/send?phone=" +
                       mobile_number + "&text=" + message_string,
                'target': 'new',
                'res_id': self.id,
            }
