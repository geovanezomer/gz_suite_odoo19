# Copyright (C) NexGen Solutions
from odoo import api, models, tools

# For view-only users we still let the web client write its own technical
# records (preferences, bus, mail, filters, ...) so the UI keeps working;
# only business data writes are blocked.
_READONLY_ALLOWED_PREFIXES = ('ir.', 'bus.', 'mail.', 'web_', 'res.users', 'res.lang', 'res.config')


class IrModelAccess(models.Model):
    _inherit = 'ir.model.access'

    @api.model
    @tools.ormcache('self.env.uid', 'mode')
    def _denied_models(self, mode):
        """ Set of model names the current user may NOT ``mode`` because of an
        access management rule (only create/write/unlink are enforced here). """
        if mode not in ('create', 'write', 'unlink') or self.env.su:
            return frozenset()

        denied = set()
        rules = self.env['access.management']._rules_for_user(self.env.uid)
        perm_field = 'perm_%s' % mode
        for line in rules.model_access_ids:
            if not line[perm_field]:
                denied.add(line.model_name)

        # View-only user: block writes to business models.
        user = self.env.user
        is_readonly = user.sudo().access_read_only or any(r.readonly for r in rules)
        if is_readonly:
            for model_name in self.env.registry.models:
                if not model_name.startswith(_READONLY_ALLOWED_PREFIXES):
                    denied.add(model_name)

        return frozenset(denied)

    def _get_allowed_models(self, mode='read'):
        allowed = super()._get_allowed_models(mode)
        denied = self._denied_models(mode)
        if denied:
            return allowed - denied
        return allowed

    @api.model
    @tools.ormcache('self.env.uid', 'model', 'mode')
    def check(self, model, mode='read', raise_exception=True):
        try:
            res = super().check(model, mode=mode, raise_exception=raise_exception)
            if not res and not raise_exception and mode in ('create', 'write', 'unlink'):
                self._log_failed_attempt(model, mode, "Access Denied (Silent)")
            return res
        except Exception as e:
            if type(e).__name__ == 'AccessError' and mode in ('create', 'write', 'unlink'):
                self._log_failed_attempt(model, mode, str(e))
            raise

    @api.model
    def _log_failed_attempt(self, model, mode, reason):
        if self.env.su:
            return
        try:
            # Use a separate cursor to ensure the log is committed even if the transaction rolls back
            with self.pool.cursor() as cr:
                env = api.Environment(cr, self.env.uid, self.env.context)
                env['access.audit.log'].create({
                    'action': 'failed',
                    'model_name': model,
                    'record_name': f'Operation: {mode.upper()}',
                    'new_value': 'Access Denied',
                    'reason': str(reason)[:250] if reason else '',
                })
        except Exception:  # noqa: BLE001
            pass
