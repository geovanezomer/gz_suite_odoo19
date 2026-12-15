# Copyright (C) NexGen Solutions
from odoo import api, models, tools


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    @tools.ormcache('self.env.uid')
    def _access_management_hidden_menu_ids(self):
        """ Menu ids hidden for the current user, including whole sub-trees. """
        rules = self.env['access.management']._rules_for_user(self.env.uid)
        menus = rules.menu_ids
        if not menus:
            return frozenset()
        # hide the selected menus together with all their descendants
        hidden = self.sudo().search([('id', 'child_of', menus.ids)])
        return frozenset(hidden.ids)

    @api.model
    @tools.ormcache('self.env.uid', 'debug')
    def _visible_menu_ids(self, debug=False):
        visible = super()._visible_menu_ids(debug)
        hidden = self._access_management_hidden_menu_ids()
        if hidden:
            return frozenset(visible) - hidden
        return visible
