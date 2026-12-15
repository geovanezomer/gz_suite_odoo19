# Copyright (C) NexGen Solutions
from odoo import api, models


class IrFilters(models.Model):
    _inherit = 'ir.filters'

    @api.model
    def get_filters(self, model, action_id=None, embedded_action_id=None, embedded_parent_res_id=None):
        result = super().get_filters(model, action_id, embedded_action_id, embedded_parent_res_id)
        if self.env.su:
            return result
        rules = self.env['access.management']._rules_for_user(self.env.uid)
        hide = any(
            line.model_name == model and line.hide_favorites
            for line in rules.model_access_ids
        )
        return [] if hide else result
