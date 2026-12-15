# -*- coding: utf-8 -*-
"""Deactivate the kit's auto-reconcile scheduled action while the bridge is installed.

The kit's cron is declared ``noupdate="1"``: a data override would not
reliably win, so it is handled here. The cron is located by model and method
(not by xmlid), and its previous state is remembered so that uninstalling the
bridge restores exactly what was there before (the kit ships it inactive).
"""
import logging

_logger = logging.getLogger(__name__)

PARAM_ESTADO = 'gz_conciliacao_kit.kit_cron_ids_ativos'
METODO = '_cron_auto_reconcile'


def _crons_do_kit(env):
    return env['ir.cron'].with_context(active_test=False).sudo().search([
        ('model_id.model', '=', 'account.bank.statement.line'),
        ('code', 'ilike', METODO),
    ])


def post_init_hook(env):
    crons = _crons_do_kit(env)
    ativos = crons.filtered('active')
    param = env['ir.config_parameter'].sudo()
    anteriores = {int(i) for i in (param.get_param(PARAM_ESTADO) or '').split(',') if i}
    param.set_param(PARAM_ESTADO, ','.join(str(i) for i in sorted(anteriores | set(ativos.ids))))
    if ativos:
        ativos.write({'active': False})
    _logger.info("gz_conciliacao_kit: kit auto-reconcile crons %s inactive (were active: %s)",
                 crons.ids, ativos.ids)


def uninstall_hook(env):
    param = env['ir.config_parameter'].sudo()
    ids = [int(i) for i in (param.get_param(PARAM_ESTADO) or '').split(',') if i]
    crons = _crons_do_kit(env).filtered(lambda c: c.id in ids)
    if crons:
        crons.write({'active': True})
    param.search([('key', '=', PARAM_ESTADO)]).unlink()
    _logger.info("gz_conciliacao_kit: kit auto-reconcile crons %s reactivated", crons.ids)
