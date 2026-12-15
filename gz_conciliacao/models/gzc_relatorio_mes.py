# -*- coding: utf-8 -*-
"""Month report of a bank account (decisao_admin §4.3 flow 9, §2.9; T13).

``gzc.relatorio.mes`` is a small wizard (journal + month) that prints the QWeb PDF
``gz_conciliacao.action_report_gzc_conciliacao`` and opens the exportable lists of exceptions.
The numbers come from ``services/saldo.py`` (same source as the screen's balance bar).
"""
import calendar

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

#: Rows printed per exception table in the PDF (the full list is the exportable list view).
MAX_LINHAS_PDF = 200


class GzcRelatorioMes(models.TransientModel):
    _name = 'gzc.relatorio.mes'
    _description = 'Bank reconciliation month report'
    _check_company_auto = True

    journal_id = fields.Many2one(
        'account.journal', string='Bank account', required=True, check_company=True,
        domain="[('type', 'in', ('bank', 'cash', 'credit'))]")
    company_id = fields.Many2one('res.company', string='Company', required=True, index=True,
                                 related='journal_id.company_id', store=True, precompute=True)
    mes = fields.Date(string='Month', required=True, default=lambda self: self._default_mes(),
                      help="Any day of the month to report. The report runs up to the last day "
                           "of that month, or up to today for the current month.")
    data_de = fields.Date(string='From', compute='_compute_datas')
    data_ate = fields.Date(string='Up to', compute='_compute_datas')

    @api.model
    def _default_mes(self):
        hoje = fields.Date.context_today(self)
        # Month closing happens in the first days of the next month.
        return hoje - relativedelta(months=1) if hoje.day <= 10 else hoje

    @api.depends('mes')
    def _compute_datas(self):
        hoje = fields.Date.context_today(self)
        for wiz in self:
            mes = wiz.mes or hoje
            ultimo = mes.replace(day=calendar.monthrange(mes.year, mes.month)[1])
            wiz.data_de = mes.replace(day=1)
            wiz.data_ate = min(ultimo, hoje) if mes <= hoje else ultimo

    # ------------------------------------------------------------- data
    def _gzc_dados(self):
        """Everything the PDF prints, as plain values and recordsets."""
        self.ensure_one()
        from ..services import saldo as svc_saldo
        journal = self.journal_id
        resumo = svc_saldo.saldo(self.env, journal, self.data_ate, self.data_de)
        registros = svc_saldo.registros_excecoes(self.env, journal, self.data_ate, self.data_de)
        rotulos = self._gzc_rotulos_explicacao()
        explicacao = [{'chave': chave, 'rotulo': rotulos[chave],
                       'valor': resumo['explicacao'][chave],
                       'n': resumo['contagens'].get(chave)}
                      for chave in svc_saldo.CHAVES_EXPLICACAO]
        return {
            'journal': journal,
            'company': journal.company_id,
            'moeda': journal.currency_id or journal.company_id.currency_id,
            'resumo': resumo,
            'explicacao': explicacao,
            'registros': {k: v[:MAX_LINHAS_PDF] for k, v in registros.items()},
            'totais': {k: len(v) for k, v in registros.items()},
            'max_linhas': MAX_LINHAS_PDF,
        }

    def _gzc_rotulos_explicacao(self):
        _ = self.env._
        return {
            'nao_conciliadas': _("Statement lines not yet informed by the bank"),
            'sem_extrato': _("Entries on the bank account without a statement line"),
            'duplicadas_suspeitas': _("Suspected duplicate lines"),
            'fora_do_razao': _("Informed lines not (or differently) posted in the ledger"),
            'saldo_inicial': _("Opening balance informed by the bank"),
            'nao_explicado': _("Not explained (gap between statement files)"),
        }

    # ---------------------------------------------------------- actions
    def action_imprimir(self):
        self.ensure_one()
        return self.env.ref('gz_conciliacao.action_report_gzc_conciliacao').report_action(self)

    def action_excecoes(self):
        """Exportable list of the exception statement lines (not reconciled or possible duplicate)."""
        self.ensure_one()
        from ..services import saldo as svc_saldo
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Exceptions · %(conta)s", conta=self.journal_id.display_name),
            'res_model': 'account.bank.statement.line',
            'view_mode': 'list',
            'views': [(self.env.ref('gz_conciliacao.gzc_excecao_linha_view_list').id, 'list')],
            'search_view_id': [self.env.ref('gz_conciliacao.gzc_excecao_linha_view_search').id],
            'domain': svc_saldo.dominio_linhas_excecao(self.journal_id, self.data_ate),
            'context': {'create': False, 'edit': False, 'delete': False},
        }

    def action_sem_extrato(self):
        """Ledger items on the bank account without a statement line of this journal."""
        self.ensure_one()
        from ..services import saldo as svc_saldo
        amls = svc_saldo.registros_excecoes(self.env, self.journal_id, self.data_ate,
                                            self.data_de)['sem_extrato']
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Entries without statement line · %(conta)s",
                               conta=self.journal_id.display_name),
            'res_model': 'account.move.line',
            'view_mode': 'list,form',
            'domain': [('id', 'in', amls.ids)],
            'context': {'create': False},
        }

    def action_revisar(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'gzc.decisao',
            'view_mode': 'list,form',
            'domain': [('journal_id', '=', self.journal_id.id), ('revisar', '=', True),
                       ('revisado_em', '=', False)],
            # Last key on purpose: a "(" right after a _() call would be read as another
            # translatable call by the .pot extractor.
            'name': self.env._("Decisions to review"),
        }


class AccountJournalRelatorioMes(models.Model):
    _inherit = 'account.journal'

    def action_gzc_relatorio_mes(self):
        """Open the month report wizard for this bank account (Reconcile screen › More)."""
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'gz_conciliacao.action_gzc_relatorio_mes')
        action['context'] = {'default_journal_id': self.id}
        return action
