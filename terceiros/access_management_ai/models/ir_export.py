# Copyright (C) NexGen Solutions
"""Server-side export enforcement."""
from odoo import _, api, models
from odoo.exceptions import AccessError


class BaseExport(models.AbstractModel):
    _inherit = 'base'

    @api.model
    def _access_management_export_config(self):
        if self.env.su:
            return False, set()
        rules = self.env['access.management']._rules_for_user(self.env.uid)
        model_lines = rules.model_access_ids.filtered(lambda line: line.model_name == self._name)
        blocked_fields = {
            line.field_name
            for line in rules.field_access_ids
            if line.model_name == self._name and (line.is_invisible or line.restrict_export)
        }
        disabled = any(not line.allow_export for line in model_lines)
        disabled = disabled or any(rule.global_hide_export for rule in rules)
        return disabled, blocked_fields

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        disabled, blocked_fields = self._access_management_export_config()
        if disabled:
            for field in res:
                res[field]['exportable'] = False
        elif blocked_fields:
            for field in blocked_fields:
                if field in res:
                    res[field]['exportable'] = False
        return res

    def export_data(self, fields_to_export, raw_data=False):
        disabled, blocked_fields = self._access_management_export_config()
        if disabled:
            raise AccessError(_('Export is disabled for this model and user.'))
            
        res = super().export_data(fields_to_export, raw_data=raw_data)
        
        if blocked_fields:
            blocked_indices = [
                i for i, path in enumerate(fields_to_export)
                if path.split('/', 1)[0].split(':', 1)[0] in blocked_fields
            ]
            if blocked_indices:
                for row in res.get('datas', []):
                    for idx in blocked_indices:
                        if idx < len(row):
                            row[idx] = ''
        return res
