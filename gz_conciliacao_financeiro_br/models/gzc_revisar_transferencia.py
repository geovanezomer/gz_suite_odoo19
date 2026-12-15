# -*- coding: utf-8 -*-
from odoo import fields, models
from odoo.tools import SQL


class GzcRevisarTransferencia(models.Model):
    """"Transfers to review": leftovers of defect D-9 for the Manager (V5 item c).

    Read only, nothing is corrected automatically. Two kinds:

    * ``transferencia_antiga``: group transfer posted by the old
      ``gz.transferencia`` (before T15): a journal entry that is neither a
      statement line nor a payment, references a transfer and moves the
      default account of a bank/cash journal of its own company directly.
      When the statement line arrives, the bank is moved twice.
    * ``extrato_rascunho``: statement line entry left in draft with two or
      more lines on the bank account (the failed attempt to reconcile the
      statement line with the transfer's bank leg).

    The Manager reverses/re-posts with confirmation from the entry itself.
    """
    _name = 'gzc.revisar.transferencia'
    _description = 'Transfer to review (D-9 leftover)'
    _auto = False
    _order = 'date desc, move_id desc'
    _rec_name = 'move_id'

    tipo = fields.Selection(
        [('transferencia_antiga', 'Old group transfer (bank moved directly)'),
         ('extrato_rascunho', 'Draft statement entry with two bank lines')],
        string='Kind', readonly=True)
    move_id = fields.Many2one('account.move', string='Journal entry', readonly=True)
    statement_line_id = fields.Many2one('account.bank.statement.line', string='Statement line',
                                        readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    journal_id = fields.Many2one('account.journal', string='Journal', readonly=True)
    date = fields.Date(string='Date', readonly=True)
    ref = fields.Char(string='Reference', readonly=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('posted', 'Posted'), ('cancel', 'Cancelled')],
        string='Status', readonly=True)
    currency_id = fields.Many2one('res.currency', string='Currency', readonly=True)
    valor_banco = fields.Monetary(string='Amount on bank account', readonly=True,
                                  currency_field='currency_id')
    linhas_banco = fields.Integer(string='Lines on bank account', readonly=True)

    @property
    def _table_query(self):
        return SQL("""
            WITH banco AS (
                SELECT m.id AS move_id,
                       count(aml.id) AS linhas_banco,
                       sum(aml.balance) AS valor_banco
                  FROM account_move m
                  JOIN account_journal j ON j.id = m.journal_id
                  JOIN account_move_line aml
                    ON aml.move_id = m.id AND aml.account_id = j.default_account_id
                 WHERE j.type IN ('bank', 'cash')
              GROUP BY m.id
            )
            SELECT m.id AS id,
                   CASE WHEN m.statement_line_id IS NULL THEN 'transferencia_antiga'
                        ELSE 'extrato_rascunho' END AS tipo,
                   m.id AS move_id,
                   m.statement_line_id AS statement_line_id,
                   m.company_id AS company_id,
                   m.journal_id AS journal_id,
                   m.date AS date,
                   m.ref AS ref,
                   m.state AS state,
                   c.currency_id AS currency_id,
                   b.valor_banco AS valor_banco,
                   b.linhas_banco AS linhas_banco
              FROM account_move m
              JOIN banco b ON b.move_id = m.id
              JOIN res_company c ON c.id = m.company_id
             WHERE (m.statement_line_id IS NULL
                    AND m.origin_payment_id IS NULL
                    AND m.move_type = 'entry'
                    AND m.state <> 'cancel'
                    AND m.ref ILIKE %s)
                OR (m.statement_line_id IS NOT NULL
                    AND m.state = 'draft'
                    AND b.linhas_banco >= 2)
        """, 'Transfer%')

    def action_abrir_lancamento(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.move_id.id,
            'view_mode': 'form',
            'target': 'current',
        }
