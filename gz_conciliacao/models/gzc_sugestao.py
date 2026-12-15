# -*- coding: utf-8 -*-
from odoo import fields, models

from . import _selecoes


class GzcSugestao(models.Model):
    """Current engine proposal for one statement line (at most one per line).

    Written in batch by ``services/sugestoes.py`` (T9); never edited by the
    user. ``aml_ids`` is the global reservation of the proposal: an open item
    reserved here is not proposed to another line of the same company
    (decisao_admin §3.5). The record is replaced on every recalculation.
    """
    _name = 'gzc.sugestao'
    _description = 'Reconciliation suggestion'
    _order = 'id desc'
    _check_company_auto = True
    _rec_name = 'statement_line_id'

    statement_line_id = fields.Many2one(
        'account.bank.statement.line', string='Statement line', required=True,
        ondelete='cascade', check_company=True)
    company_id = fields.Many2one(
        'res.company', string='Company', related='statement_line_id.company_id',
        store=True, precompute=True, index=True, required=True)
    acao = fields.Selection(_selecoes.ACOES, string='Action', required=True, default='nenhuma')
    faixa_motor = fields.Selection(_selecoes.FAIXAS, string='Engine band', required=True,
                                   default='nenhuma')
    pronto = fields.Boolean(string='Ready', help="Green and inside the company policy.")
    exibicao = fields.Selection(_selecoes.EXIBICOES, string='Display level', required=True,
                                default='sem')
    camada = fields.Char(string='Layer', help="Engine layer that produced it, e.g. L2_documento.")
    aml_ids = fields.Many2many(
        'account.move.line', 'gzc_sugestao_aml_rel', 'sugestao_id', 'aml_id',
        string='Reserved items', check_company=True)
    dados = fields.Json(string='Details')
    regra_id = fields.Many2one('account.reconcile.model', string='Rule', ondelete='set null',
                               check_company=True, index='btree_not_null')
    padrao_id = fields.Many2one('gzc.padrao', string='Pattern', ondelete='set null',
                                check_company=True, index='btree_not_null')
    impressao = fields.Char(string='Fingerprint', size=40,
                            help="SHA-1 of the proposal; a batch skips lines whose fingerprint changed.")
    versao_motor = fields.Char(string='Engine version')
    calculada_em = fields.Datetime(string='Calculated on')

    _linha_unica = models.UniqueIndex(
        "(statement_line_id)",
        "A statement line has at most one current suggestion.",
    )
    _company_exibicao_idx = models.Index("(company_id, exibicao)")
