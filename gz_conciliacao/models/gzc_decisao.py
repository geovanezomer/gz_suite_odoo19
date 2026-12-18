# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from . import _selecoes

#: The only fields an existing decision accepts in ``write`` (decisao_admin §2.2).
CAMPOS_GRAVAVEIS = frozenset({'decisao_desfeita_id', 'revisado_por_id', 'revisado_em', 'revisar'})


class GzcDecisao(models.Model):
    """Immutable audit record of every reconciliation decision (one source for metrics).

    Created by ``services/auditoria.py`` for every apply/undo, whatever the
    channel (ui, batch, auto, mcp, import, legacy), as superuser with the real
    user: Operators and Managers only read it (audit A-2). After creation only
    the review fields and the undo link can change, through the services;
    deletion is reserved to ``base.group_system`` (data protection requests,
    test clean-up).

    ``regra_id``, ``faixa`` and ``exibicao`` duplicate keys of
    ``sugestao_json`` on purpose: they are what ``_read_group`` needs for the
    rule counters and the circuit breaker (JSON keys cannot be grouped).
    """
    _name = 'gzc.decisao'
    _description = 'Reconciliation decision'
    _inherit = ['mail.thread']
    _order = 'id desc'
    _check_company_auto = True
    # Readers (Operator/Manager) may comment in the chatter: a note does not touch the trail.
    _mail_post_access = 'read'

    company_id = fields.Many2one('res.company', string='Company', required=True, index=True,
                                 readonly=True)
    statement_line_id = fields.Many2one(
        'account.bank.statement.line', string='Statement line', ondelete='set null',
        check_company=True, readonly=True)
    journal_id = fields.Many2one('account.journal', string='Journal', check_company=True,
                                 readonly=True)
    acao = fields.Selection(_selecoes.ACOES, string='Action', required=True, readonly=True)
    aml_ids = fields.Many2many(
        'account.move.line', 'gzc_decisao_aml_rel', 'decisao_id', 'aml_id',
        string='Matched items', readonly=True)
    rateio_json = fields.Json(string='Split', readonly=True)
    currency_id = fields.Many2one('res.currency', string='Currency',
                                  compute='_compute_currency_id')
    valor = fields.Monetary(string='Amount', currency_field='currency_id', readonly=True)
    diferenca = fields.Monetary(string='Difference', currency_field='currency_id', readonly=True)
    diferenca_account_id = fields.Many2one('account.account', string='Difference account',
                                           check_company=True, readonly=True)
    move_ids = fields.Many2many(
        'account.move', 'gzc_decisao_move_rel', 'decisao_id', 'move_id',
        string='Journal entries', readonly=True)
    sugestao_json = fields.Json(string='Suggestion snapshot', readonly=True)
    regra_id = fields.Many2one('account.reconcile.model', string='Rule', ondelete='set null',
                               index='btree_not_null', readonly=True)
    faixa = fields.Selection(_selecoes.FAIXAS, string='Suggested band', readonly=True)
    exibicao = fields.Selection(_selecoes.EXIBICOES, string='Suggested level', readonly=True)
    resultado = fields.Selection(
        [('aceitou', 'Accepted'), ('ajustou', 'Adjusted'), ('manual', 'Manual'),
         ('rejeitou', 'Rejected'), ('desfeita', 'Undo'), ('corrigida', 'Corrected'),
         ('dispensada', 'Dismissed from Complete')],
        string='Outcome', required=True, readonly=True)
    canal = fields.Selection(
        [('ui', 'Screen'), ('lote', 'Batch'), ('auto', 'Automatic'), ('mcp', 'MCP'),
         ('importacao', 'Import'), ('legado', 'Legacy')],
        string='Channel', required=True, readonly=True)
    user_id = fields.Many2one('res.users', string='User', required=True, readonly=True,
                              default=lambda self: self.env.user)
    chave = fields.Char(string='Key', copy=False, readonly=True)
    lote_id = fields.Many2one('gzc.lote', string='Batch', ondelete='set null',
                              check_company=True, index='btree_not_null', readonly=True)
    decisao_desfeita_id = fields.Many2one(
        'gzc.decisao', string='Undone decision', ondelete='set null', check_company=True,
        index='btree_not_null')
    justificativa = fields.Text(string='Justification', readonly=True)
    # CONC12: versions of the booking. A correction is a new decision (``resultado =
    # 'corrigida'``) pointing to the version it replaced; ``gravado_json`` is what each
    # version left on the bank entry (counterpart lines), so Undo can go back to it.
    decisao_anterior_id = fields.Many2one(
        'gzc.decisao', string='Previous version', ondelete='set null', check_company=True,
        index='btree_not_null', readonly=True)
    gravado_json = fields.Json(string='What was booked', readonly=True)
    # CONC12 (owner's decision 15/12): a copy of the bank line, so that the trail still says
    # which line it was after a Manager undoes the import that created it (``valor`` is the
    # amount). Filled on create; the 19.0.1.2.1 migration fills the older decisions.
    linha_data = fields.Date(string='Bank line date', readonly=True)
    linha_historico = fields.Char(string='Bank line description', readonly=True)
    # Indexed by the partial index ``_company_revisar_idx`` below.
    revisar = fields.Boolean(string='To review',
                             help="Applied outside the company policy: waits in the Manager's "
                                  "'To review' queue.")
    revisado_por_id = fields.Many2one('res.users', string='Reviewed by')
    revisado_em = fields.Datetime(string='Reviewed on')
    motivo_revisar = fields.Char(string='Review reason', readonly=True)
    versao_motor = fields.Char(string='Engine version', readonly=True)

    _linha_chave_unica = models.UniqueIndex(
        "(statement_line_id, chave)",
        "This decision was already recorded (same line and key).",
    )
    _company_canal_idx = models.Index("(company_id, canal, create_date)")
    _company_revisar_idx = models.Index("(company_id, revisar) WHERE revisar")

    @api.depends('journal_id.currency_id', 'company_id.currency_id')
    def _compute_currency_id(self):
        for decisao in self:
            decisao.currency_id = decisao.journal_id.currency_id or decisao.company_id.currency_id

    @api.model_create_multi
    def create(self, vals_list):
        # Audit A-2 (V25): the trail is written only by ``services/auditoria.py`` (superuser,
        # real user, validated channel) and by the install hooks of the bridges. A user —
        # even with a create ACL added later by mistake — never writes a decision directly.
        if not self.env.su:
            raise AccessError(self.env._(
                "Reconciliation decisions are recorded by the reconciliation itself and cannot "
                "be created by hand. Reconcile the line in the Reconcile screen."))
        Linha = self.env['account.bank.statement.line']
        for vals in vals_list:
            if vals.get('statement_line_id') and (not vals.get('company_id')
                                                  or not vals.get('journal_id')):
                linha = Linha.browse(vals['statement_line_id'])
                vals.setdefault('company_id', linha.company_id.id)
                vals.setdefault('journal_id', linha.journal_id.id)
            if vals.get('statement_line_id'):
                linha = Linha.browse(vals['statement_line_id'])
                vals.setdefault('linha_data', linha.date)
                vals.setdefault('linha_historico', linha.payment_ref or False)
                if vals.get('valor') is None:
                    vals['valor'] = linha.amount
        return super().create(vals_list)

    def write(self, vals):
        permitidos = CAMPOS_GRAVAVEIS | set(self.env['mail.thread']._fields)
        proibidos = sorted(set(vals) - permitidos)
        if proibidos:
            raise UserError(self.env._(
                "Reconciliation decisions are an immutable audit trail: %(fields)s cannot be "
                "changed. To correct a reconciliation, undo it and reconcile again; the undo "
                "is recorded as a new decision.",
                fields=", ".join(proibidos)))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_so_sistema(self):
        if not (self.env.su or self.env.user.has_group('base.group_system')):
            raise AccessError(self.env._(
                "Reconciliation decisions are an audit trail and only a system administrator "
                "can delete them. To revert a reconciliation, use Undo instead."))
