# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import models, fields, _
from odoo.exceptions import UserError


class MessageMailComposer(models.TransientModel):
    """Wizard para compor e enviar e-mails."""
    _name = 'message.mail.composer'
    _description = 'Compositor de E-mail'

    subject = fields.Char(string='Assunto', required=True)
    email_from = fields.Char(
        string='De',
        required=True,
        default=lambda self: self._get_default_email_from()
    )
    email_to = fields.Char(string='Para', required=True)
    email_cc = fields.Char(string='Cc')
    body = fields.Html(string='Corpo', required=True)
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'message_mail_composer_attachment_rel',
        'composer_id',
        'attachment_id',
        string='Anexos'
    )

    def _get_default_email_from(self):
        """Retorna o e-mail formatado com o nome do usuário"""
        user = self.env.user
        if user.email:
            # Formato: "Nome do Usuário <usuario@exemplo.com>"
            return f"{user.name} <{user.email}>"
        return user.name

    def action_send_mail(self):
        """Envia o e-mail"""
        self.ensure_one()
        if not self.email_to:
            raise UserError(_('Informe ao menos um destinatário.'))
        # Create mail.mail record
        mail_values = {
            'subject': self.subject,
            'email_from': self.email_from,
            'email_to': self.email_to,
            'email_cc': self.email_cc,
            'body_html': self.body,
            'attachment_ids': [(6, 0, self.attachment_ids.ids)],
            'auto_delete': True,
        }
        mail = self.env['mail.mail'].create(mail_values)
        mail.send()
        return {'type': 'ir.actions.act_window_close'}
