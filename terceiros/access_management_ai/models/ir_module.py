# Copyright (C) NexGen Solutions
from odoo import _, api, models
from odoo.exceptions import AccessError


class IrModuleModule(models.Model):
    _inherit = 'ir.module.module'

    def _access_management_module_change_allowed(self):
        if self.env.is_superuser():
            return True
        rules = self.env['access.management']._rules_for_user(self.env.uid)
        if self.env.user.sudo().access_read_only or any(
                rule.block_module_management for rule in rules):
            raise AccessError(_('You are not allowed to install, update, or uninstall modules.'))
        return True

    @classmethod
    def _access_management_guard_values(cls, env):
        if env.is_superuser():
            return
        rules = env['access.management']._rules_for_user(env.uid)
        if env.user.sudo().access_read_only or any(
                rule.block_module_management for rule in rules):
            raise AccessError(_('You are not allowed to modify module management records.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._access_management_guard_values(self.env)
        return super().create(vals_list)

    def write(self, vals):
        self._access_management_guard_values(self.env)
        return super().write(vals)

    def unlink(self):
        self._access_management_guard_values(self.env)
        return super().unlink()

    def button_immediate_install(self):
        self._access_management_module_change_allowed()
        return super().button_immediate_install()

    def button_immediate_upgrade(self):
        self._access_management_module_change_allowed()
        return super().button_immediate_upgrade()

    def button_immediate_uninstall(self):
        self._access_management_module_change_allowed()
        return super().button_immediate_uninstall()

    def button_install(self):
        self._access_management_module_change_allowed()
        return super().button_install()

    def button_upgrade(self):
        self._access_management_module_change_allowed()
        return super().button_upgrade()

    def button_uninstall(self):
        self._access_management_module_change_allowed()
        return super().button_uninstall()
