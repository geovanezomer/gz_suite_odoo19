# -*- coding: utf-8 -*-
"""Reparenta o menu. O hook de instalação não roda em upgrade."""
from odoo import api, SUPERUSER_ID

from odoo.addons.gz_rh_clts_pjs.hooks import post_init_hook


def migrate(cr, version):
    post_init_hook(api.Environment(cr, SUPERUSER_ID, {}))
