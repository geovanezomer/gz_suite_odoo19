# -*- coding: utf-8 -*-
from odoo import fields, models


class GzcImportacao(models.Model):
    """Legacy key of an import copied from ``gz.extrato.importado`` (makes the hook idempotent)."""
    _inherit = 'gzc.importacao'

    legado_extrato_id = fields.Integer(
        string='Legacy import id', readonly=True, copy=False, index='btree_not_null',
        help="Id of the gz.extrato.importado record this import was migrated from.")

    _legado_extrato_unico = models.UniqueIndex(
        "(legado_extrato_id) WHERE legado_extrato_id IS NOT NULL",
        "This legacy import was already migrated.",
    )
