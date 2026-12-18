# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

#: Batch size of the daily reopening job (decisao_admin §2.8).
LOTE_CRON = 200


class AccountBankStatementLine(models.Model):
    """Reconciliation fields on the statement line (decisao_admin §2.2).

    None of these fields is in the list watched by ``_synchronize_to_moves``
    (payment_ref, amount, amount_currency, foreign_currency_id, currency_id,
    partner_id), so writing them never rewrites the line's journal entry.

    ``gzc_estado`` (stored) — precedence, first match wins:

    1. ``aguardando_par``: the line has an intercompany pair
       (``gzc_linha_par_id``) and the two sides are not both reconciled
       (e.g. side A applied, user had no access to company B: §3.7 item 8).
       Undoing an intercompany transfer must clear ``gzc_linha_par_id`` on
       both lines (T6), otherwise they stay here.
    2. ``conciliada``: ``is_reconciled``.
    3. ``adiada``: ``gzc_adiada_ate`` is a date **after today** at compute time.
    4. ``pendente``: anything else.

    Because "today" is not a dependency, a postponed line does not reopen by
    itself at midnight: the daily job ``_cron_gzc_reabrir_adiadas`` clears
    ``gzc_adiada_ate`` once it is due, which triggers the recompute. Between
    midnight and the job run the line still reads ``adiada``; queries that
    need exactness can add ``gzc_adiada_ate > today``.
    """
    _inherit = 'account.bank.statement.line'

    gzc_fitid = fields.Char(string='Bank transaction ID', copy=False,
                            help="Bank transaction id (OFX FITID) of the imported line.")
    gzc_importacao_id = fields.Many2one(
        'gzc.importacao', string='Import', ondelete='set null', copy=False,
        check_company=True, index='btree_not_null')
    gzc_adiada_ate = fields.Date(string='Postponed until', copy=False)
    gzc_adiada_motivo = fields.Char(string='Postpone reason', copy=False)
    gzc_responsavel_id = fields.Many2one('res.users', string='Responsible', copy=False)
    # CONC12 (owner's decision 15/12): dismissed from the Complete queue with a reason (e.g.
    # 999999, investment income without an identifiable partner). Recorded in the trail
    # (``gzc.decisao`` ``dispensada``); cleared when the reconciliation is undone.
    gzc_completar_dispensa = fields.Char(string='Dismissed from Complete', copy=False)
    gzc_linha_par_id = fields.Many2one(
        'account.bank.statement.line', string='Intercompany pair line', copy=False,
        ondelete='set null', index='btree_not_null',
        help="Statement line on the other company of an intercompany transfer "
             "(different company by design, hence no company check).")
    gzc_possivel_duplicata = fields.Boolean(
        string='Possible duplicate', copy=False,
        help="Imported with the same date and amount as an existing line but a different "
             "description. Check before reconciling.")
    gzc_estado = fields.Selection(
        [('pendente', 'To reconcile'), ('adiada', 'Postponed'),
         ('aguardando_par', 'Waiting for pair'), ('conciliada', 'Reconciled')],
        string='Reconciliation status', compute='_compute_gzc_estado', store=True)
    gzc_sugestao_ids = fields.One2many('gzc.sugestao', 'statement_line_id',
                                       string='Suggestions')
    gzc_sugestao_id = fields.Many2one('gzc.sugestao', string='Suggestion',
                                      compute='_compute_gzc_sugestao_id')

    _gzc_fitid_unico = models.UniqueIndex(
        "(journal_id, gzc_fitid) WHERE gzc_fitid IS NOT NULL",
        "A line with this FITID already exists in this journal (duplicate transaction).",
    )
    # ``date`` lives on account_move (_inherits): ``internal_index`` starts with
    # the date (YYYYMMDD...) and is the core's own sort key for statement lines.
    _gzc_company_estado_idx = models.Index("(company_id, gzc_estado, internal_index)")

    @api.depends('is_reconciled', 'gzc_adiada_ate', 'gzc_linha_par_id',
                 'gzc_linha_par_id.is_reconciled')
    def _compute_gzc_estado(self):
        for linha in self:
            # sudo: the pair lives in another company; only its flag is read.
            par = linha.sudo().gzc_linha_par_id
            hoje = fields.Date.context_today(linha)
            if par and not (linha.is_reconciled and par.is_reconciled):
                linha.gzc_estado = 'aguardando_par'
            elif linha.is_reconciled:
                linha.gzc_estado = 'conciliada'
            elif linha.gzc_adiada_ate and linha.gzc_adiada_ate > hoje:
                linha.gzc_estado = 'adiada'
            else:
                linha.gzc_estado = 'pendente'

    @api.depends('gzc_sugestao_ids')
    def _compute_gzc_sugestao_id(self):
        for linha in self:
            linha.gzc_sugestao_id = linha.gzc_sugestao_ids[:1]

    @api.ondelete(at_uninstall=False)
    def _gzc_unlink_sem_decisao(self):
        """CONC12 (finding 9): a bank line with a reconciliation decision is never deleted.

        Its decisions are the audit trail of what was booked, by whom and why; deleting the line
        left them orphaned (``gzc.decisao.statement_line_id`` is ``ondelete='set null'``). The
        refusal names the line and its last decision. Read as superuser: the trail is read-only
        for everybody and the user may not see every company of the selection.

        The same check guards the line's journal entry (``account.move``, whose deletion
        cascades to the line without calling this hook — CONC12 BUG-5).
        """
        self._gzc_exigir_sem_decisao()

    def _gzc_exigir_sem_decisao(self):
        """Refuse when any of these bank lines has a reconciliation decision (see above).

        Exception (owner's decision 15/12): a Reconciliation Manager undoing the import that
        created the lines (``services.importador.desfazer``, which passes a context token no
        RPC call can forge), once every decision keeps its copy of the line (date, amount,
        description)."""
        from ..services import importador
        if self.env.context.get(importador.CONTEXTO_DESFAZER) is importador.PERMISSAO_DESFAZER \
                and self.env.user.has_group('gz_conciliacao.group_gzc_gestor'):
            sem_copia = self.env['gzc.decisao'].sudo().search_count(
                [('statement_line_id', 'in', self.ids), ('linha_data', '=', False)])
            if not sem_copia:
                return
        decisoes = self.env['gzc.decisao'].sudo().search(
            [('statement_line_id', 'in', self.ids)], order='id desc')
        if not decisoes:
            return
        ultima = decisoes[0]
        linha = ultima.statement_line_id
        raise UserError(self.env._(
            "The bank line of %(data)s (%(historico)s) cannot be deleted: it has %(n)s "
            "reconciliation decision(s) in the audit trail, the last one by %(user)s. Undo its "
            "reconciliation in the Reconcile screen and keep the line; if it is a duplicate, "
            "leave it reconciled against the duplicate entry. If the line came from an import "
            "into the wrong account, a Reconciliation Manager can undo that import.",
            data=linha.date.strftime('%d/%m/%Y') if linha.date else '-',
            historico=linha.payment_ref or '-', n=len(decisoes), user=ultima.user_id.name))

    def _gzc_reabrir_adiadas(self, limite=LOTE_CRON):
        """Clear due postponements (``gzc_adiada_ate <= today``); returns (done, remaining)."""
        dominio = [('gzc_adiada_ate', '!=', False),
                   ('gzc_adiada_ate', '<=', fields.Date.context_today(self))]
        linhas = self.search(dominio, limit=limite)
        linhas.write({'gzc_adiada_ate': False})
        restantes = self.search_count(dominio) if len(linhas) == limite else 0
        return len(linhas), restantes

    @api.model
    def _cron_gzc_reabrir_adiadas(self):
        """Daily job ``gzc_reabrir_adiadas`` (replaces ``_cron_gz_reabrir_adiadas``)."""
        Cron = self.env['ir.cron']
        while True:
            feitas, restantes = self._gzc_reabrir_adiadas()
            _logger.info("gzc_reabrir_adiadas: %s lines reopened, %s remaining", feitas, restantes)
            tempo = Cron._commit_progress(feitas, remaining=restantes)
            if not restantes or tempo <= 0:
                break
