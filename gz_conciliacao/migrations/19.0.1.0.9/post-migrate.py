# -*- coding: utf-8 -*-
"""19.0.1.0.9 (audit N-1, V29): approval of the reconciliation rules that already exist."""
from odoo import api, SUPERUSER_ID

from odoo.addons.gz_conciliacao.hooks import aprovar_regras_existentes


def migrate(cr, version):
    if not version:
        return
    aprovar_regras_existentes(api.Environment(cr, SUPERUSER_ID, {}))
