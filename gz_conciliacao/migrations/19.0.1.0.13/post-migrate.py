# -*- coding: utf-8 -*-
"""19.0.1.0.13: technical accounts (bank suspense, outstanding payments...) are never a category.

Revokes the classification patterns already learned on them (see ``hooks.revogar_padroes_tecnicos``).
"""
from odoo import api, SUPERUSER_ID

from odoo.addons.gz_conciliacao.hooks import revogar_padroes_tecnicos


def migrate(cr, version):
    if not version:
        return
    revogar_padroes_tecnicos(api.Environment(cr, SUPERUSER_ID, {}))
