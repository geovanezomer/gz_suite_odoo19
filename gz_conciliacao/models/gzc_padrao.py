# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from . import _selecoes


class GzcPadrao(models.Model):
    """Learned pattern: key (document / partner / text) → destination (decisao_admin D4, §3.8).

    Scope = company + direction (journal is informative only). The counters
    (``n_pos``, ``n_neg``, ``predominancia`` ...) are *materialized* from the
    events by ``services/aprendizado.py`` (T8) and never incremented in place:
    rebuilding twice gives the same numbers (defect D-3).
    Access: Operators read; only the learning service (sudo) and Managers write.
    """
    _name = 'gzc.padrao'
    _description = 'Learned reconciliation pattern'
    _order = 'company_id, sentido, tipo, chave'
    _check_company_auto = True
    _rec_name = 'chave'

    company_id = fields.Many2one('res.company', string='Company', required=True, index=True,
                                 default=lambda self: self.env.company)
    sentido = fields.Selection(_selecoes.SENTIDOS, string='Direction', required=True)
    tipo = fields.Selection(
        [('classificacao', 'Classification'), ('parceiro', 'Partner')],
        string='Type', required=True)
    tipo_chave = fields.Selection(
        [('documento', 'Document'), ('parceiro', 'Partner'), ('texto', 'Text')],
        string='Key type', required=True)
    chave = fields.Char(string='Key', required=True)
    destino_account_id = fields.Many2one('account.account', string='Account',
                                         check_company=True, ondelete='cascade')
    destino_partner_id = fields.Many2one('res.partner', string='Partner',
                                         check_company=True, ondelete='cascade')
    destino_product_id = fields.Many2one('product.product', string='Product',
                                         check_company=True, ondelete='set null')
    destino_analytic = fields.Json(string='Analytic distribution')
    estado = fields.Selection(
        [('ativo', 'Active'), ('revogado', 'Forgotten')],
        string='Status', required=True, default='ativo')
    n_pos = fields.Integer(string='Confirmations', readonly=True)
    n_neg = fields.Integer(string='Corrections', readonly=True)
    predominancia = fields.Float(string='Predominance', digits=(16, 4), readonly=True,
                                 help="Share of this destination among all destinations of the key.")
    ultimo_negativo_em = fields.Datetime(string='Last correction', readonly=True)
    mediana_valor = fields.Float(string='Median amount', readonly=True)
    ultima_vez = fields.Datetime(string='Last seen', readonly=True)
    evento_ids = fields.One2many('gzc.padrao.evento', 'padrao_id', string='Events')

    _chave_destino_unica = models.UniqueIndex(
        "(company_id, sentido, tipo, chave, COALESCE(destino_account_id, 0), "
        "COALESCE(destino_partner_id, 0))",
        "This pattern already exists for the company, direction, key and destination.",
    )

    @api.model
    def _cron_gzc_reconstruir_aprendizado(self):
        """Cron ``gzc_reconstruir_aprendizado`` (decisao_admin §2.8 item 2): rebuild the
        learning of queued / never-rebuilt companies, one commit per company."""
        from ..services import aprendizado
        aprendizado.cron_reconstruir(self.env)


class GzcPadraoEvento(models.Model):
    """One positive or negative piece of evidence for a pattern (idempotent by unique index)."""
    _name = 'gzc.padrao.evento'
    _description = 'Learned pattern event'
    _order = 'id desc'
    _check_company_auto = True

    padrao_id = fields.Many2one('gzc.padrao', string='Pattern', required=True,
                                ondelete='cascade', check_company=True)
    company_id = fields.Many2one(
        'res.company', string='Company', related='padrao_id.company_id',
        store=True, precompute=True, index=True, required=True)
    statement_line_id = fields.Many2one(
        'account.bank.statement.line', string='Statement line', required=True,
        ondelete='cascade', check_company=True)
    decisao_id = fields.Many2one('gzc.decisao', string='Decision', ondelete='set null',
                                 check_company=True, index='btree_not_null')
    tipo = fields.Selection([('positivo', 'Positive'), ('negativo', 'Negative')],
                            string='Type', required=True)
    origem = fields.Selection([('decisao', 'Decision'), ('historico', 'History')],
                              string='Origin', required=True, default='decisao')

    _linha_padrao_tipo_unico = models.UniqueIndex(
        "(statement_line_id, padrao_id, tipo)",
        "This statement line already counted for this pattern.",
    )
    _padrao_idx = models.Index("(padrao_id, tipo)")

    @api.constrains('statement_line_id', 'padrao_id')
    def _check_mesma_empresa(self):
        # check_company accepts parent/branch companies; a pattern learns only
        # from lines of its own company (defect D-4: learning in the wrong company).
        for evento in self:
            if evento.statement_line_id.company_id != evento.padrao_id.company_id:
                raise ValidationError(self.env._(
                    "A pattern event must belong to the same company as its statement line."))
