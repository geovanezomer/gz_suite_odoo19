# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import urllib.parse as urllib

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.gz_telefone import normalizar_telefone


class WhatsappSendMessage(models.TransientModel):
    """ Wizard para envio de mensagem via WhatsApp."""
    _name = 'whatsapp.send.message'
    _description = 'Envio de Mensagem via WhatsApp'

    partner_id = fields.Many2one('res.partner',
                                 string="Destinatário",
                                 help="Contato")
    mobile = fields.Char(string="Número de Contato",
                         required=True,
                         help="Número de celular do contato")
    message = fields.Text(string="Mensagem",
                          required=True,
                          help="Mensagem a ser enviada")
    image_1920 = fields.Binary(string='Imagem', help="Imagem do contato")

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """ Preenche o número de contato e a imagem do contato selecionado."""
        self.mobile = self.partner_id.phone
        self.image_1920 = self.partner_id.image_1920

    def send_message(self):
        """ Redireciona para o WhatsApp Web com os parâmetros necessários.
        Usa urllib.parse.quote para escapar corretamente acentos e
        caracteres especiais (essencial em mensagens em português).
        """
        if self.message and self.mobile:
            # normalizar_telefone acrescenta o DDI quando falta — sem ele
            # o WhatsApp resolve o número pelo país do remetente, o que
            # funciona por acaso e abre conversa errada quando não.
            mobile_number = normalizar_telefone(self.mobile)
            if not mobile_number:
                raise UserError(_(
                    'O número informado (%s) não forma um telefone válido '
                    'para o WhatsApp.'
                ) % self.mobile)
            message_string = urllib.quote(self.message)
            if self.partner_id:
                self.partner_id.message_post(body=self.message)
            return {
                'type': 'ir.actions.act_url',
                'url': "https://api.whatsapp.com/send?phone=" +
                       mobile_number + "&text=" + message_string,
                'target': 'new',
                'res_id': self.id,
            }
