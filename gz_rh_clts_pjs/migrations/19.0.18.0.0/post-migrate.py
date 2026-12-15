# -*- coding: utf-8 -*-
"""Semeia o allow-list do MCP em base já instalada.

`post_init_hook` só roda na instalação. Quem já tem o módulo e faz
`-u` não passaria por ele — e a contabilidade continuaria sem
conseguir lançar a folha pelo MCP.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    from odoo.addons.gz_rh_clts_pjs.hooks import post_init_hook
    post_init_hook(env)
