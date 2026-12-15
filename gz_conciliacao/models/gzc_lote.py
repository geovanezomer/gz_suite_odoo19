# -*- coding: utf-8 -*-
from odoo import fields, models


class GzcLote(models.Model):
    """A batch action (confirm, classify, postpone, undo, automatic run).

    ``chave`` is the client UUID of the click: the same key returns the same
    batch (idempotency, decisao_admin §2.4 ``aplicar_lote``).
    """
    _name = 'gzc.lote'
    _description = 'Reconciliation batch'
    _order = 'id desc'
    _check_company_auto = True
    _rec_name = 'chave'

    company_id = fields.Many2one('res.company', string='Company', required=True, index=True,
                                 default=lambda self: self.env.company)
    chave = fields.Char(string='Key', required=True, copy=False)
    tipo = fields.Selection(
        [('confirmar', 'Confirm'), ('classificar', 'Classify'), ('adiar', 'Postpone'),
         ('desfazer', 'Undo'), ('auto', 'Automatic')],
        string='Type', required=True)
    user_id = fields.Many2one('res.users', string='User', required=True,
                              default=lambda self: self.env.user)
    decisao_ids = fields.One2many('gzc.decisao', 'lote_id', string='Decisions')
    resumo_json = fields.Json(string='Summary')

    _chave_unica = models.UniqueIndex(
        "(company_id, chave)",
        "This batch was already processed (same key).",
    )
