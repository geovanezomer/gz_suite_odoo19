# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from itertools import groupby
from odoo.tools.translate import _
from odoo import models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    """
    This class extends the 'sale.order' model to add custom functionalities
    related to WhatsApp messaging.
    """
    _inherit = 'sale.order'

    def _gz_is_simplified_checkout_eligible(self):
        """Retorna True se o pedido é composto exclusivamente por
        inscrições de eventos com "Simplificar Checkout" ativado
        (event.event.gz_simplify_checkout), sem nenhum produto físico
        misturado no carrinho.

        Usado para reduzir os campos obrigatórios do checkout (ver
        controllers/checkout.py) a apenas nome, e-mail, telefone, CPF e
        CEP, ocultando rua/número/complemento/cidade/estado.
        """
        self.ensure_one()
        lines = self.order_line.filtered(lambda l: not l.display_type)
        if not lines:
            return False
        event_lines = lines.filtered('event_id')
        if len(event_lines) != len(lines):
            # Há produtos que não são de evento no carrinho — não simplifica
            return False
        events = event_lines.event_id
        return bool(events) and all(events.mapped('gz_simplify_checkout'))

    def _needs_customer_address(self):
        """No Odoo 19, este método (via WebsiteSale._needs_address) é a fonte
        única que decide se o checkout exige endereço completo. Retornando
        False para carrinhos elegíveis ao checkout simplificado, os campos
        obrigatórios caem para o conjunto base (nome/e-mail + CPF via
        l10n_latam) — sem rua, número, bairro, cidade ou estado.
        Telefone e CEP são readicionados no controller
        (controllers/checkout.py)."""
        if self._gz_is_simplified_checkout_eligible():
            return False
        return super()._needs_customer_address()

    def action_send_whatsapp(self):
        """ Action for sending whatsapp message."""
        compose_form_id = self.env.ref(
            'gz_addons.whatsapp_send_message_view_form').id
        ctx = dict(self.env.context)
        message_template = self.company_id.whatsapp_message
        default_message = ("Hi" + " " + self.partner_id.name + ',' + '\n' +
                           "Your quotation" + ' ' + self.name + ' ' + "amounting" + ' '
                           + str(
                    self.amount_total) + self.currency_id.symbol + ' ' +
                           "is ready for review.Do not hesitate to contact us if you "
                           "have any questions.")
        message = message_template if message_template else default_message
        ctx.update({
            'default_message': message,
            'default_partner_id': self.partner_id.id,
            'default_mobile': self.partner_id.phone,
            'default_image_1920': self.partner_id.image_1920,
        })
        return {
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'res_model': 'whatsapp.send.message',
            'views': [(compose_form_id, 'form')],
            'view_id': compose_form_id,
            'target': 'new',
            'context': ctx,
        }

    def check_customers(self, partner_ids):
        """ Check if the selected sale orders belong to the same customer."""
        partners = groupby(partner_ids)
        return next(partners, True) and not next(partners, False)

    def action_whatsapp_multi(self):
        """
        Initiate WhatsApp messaging for multiple sale orders and open a message
        composition wizard.
        """
        sale_order_ids = self.env['sale.order'].browse(
            self.env.context.get('active_ids'))
        partner_ids = []
        for sale in sale_order_ids:
            partner_ids.append(sale.partner_id.id)
        partner_check = self.check_customers(partner_ids)
        if partner_check:
            sale_numbers = ", ".join(sale_order_ids.mapped('name'))
            compose_form_id = self.env.ref(
                'gz_addons.whatsapp_send_message_view_form').id
            ctx = dict(self.env.context)
            message = (
                f"Hi {sale_order_ids[0].partner_id.name},\n\n"
                f"Your orders:\n"
                f"{sale_numbers}\n\n"
                f"are ready for review. Do not hesitate to contact us if you have any questions."
            )
            ctx.update({
                'default_message': message,
                'default_partner_id': sale_order_ids[0].partner_id.id,
                'default_mobile': sale_order_ids[0].partner_id.phone,
                'default_image_1920': sale_order_ids[0].partner_id.image_1920,
            })
            return {
                'type': 'ir.actions.act_window',
                'view_mode': 'form',
                'res_model': 'whatsapp.send.message',
                'views': [(compose_form_id, 'form')],
                'view_id': compose_form_id,
                'target': 'new',
                'context': ctx,
            }
        else:
            raise UserError(_(
                'It appears that you have selected orders from multiple'
                ' customers. Please select orders from a single customer.'))
