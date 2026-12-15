from odoo import SUPERUSER_ID, api

def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    from odoo.addons.gz_rh_clts_pjs.hooks import post_init_hook
    post_init_hook(env)
