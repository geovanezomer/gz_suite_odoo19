# -*- coding: utf-8 -*-
"""Subcategoria e sinônimos dos exames novos (27/09/2026) — só onde vazio."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["gz.clinica.exame.catalogo"].with_context(active_test=False)._gz_classificar_catalogo()
