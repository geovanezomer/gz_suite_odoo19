# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    """Reconciliation policy: one source of truth per company (decisao_admin §2.2/§2.7).

    Every consumer (suggest, simulate, apply, batch, MCP) reads these fields
    through ``services/contexto.py``. Edited in Settings › Accounting.
    """
    _inherit = 'res.company'

    # --- Display (V16, owner T12) -------------------------------------------
    gzc_sigla = fields.Char(
        string='Short code',
        size=6,
        help="Badge that identifies the company in the Reconcile queue when several companies "
             "are shown (e.g. FOR, MFU). Up to 6 characters; empty = initials of the name.",
    )

    # --- Tolerances -------------------------------------------------------
    gzc_tol_valor = fields.Monetary(
        string='Amount tolerance',
        currency_field='currency_id',
        default=0.0,
        help="Maximum gap between the bank amount and the matched items that is still "
             "treated as an exact match. Keep it at 0.00 unless your bank rounds amounts.",
    )
    gzc_dif_abs = fields.Monetary(
        string='Immaterial difference (amount)',
        currency_field='currency_id',
        default=1.0,
        help="A difference up to this amount (and up to the percentage below) is immaterial: "
             "any reconciler may write it off to the configured difference account. "
             "Above it only a Manager can write it off, with a justification.",
    )
    gzc_dif_pct = fields.Float(
        string='Immaterial difference (%)',
        default=0.5,
        digits=(16, 2),
        help="Percentage of the bank amount that is still an immaterial difference. "
             "Both limits (amount and percentage) must hold. 0.5 means half a percent.",
    )
    gzc_janela_antes = fields.Integer(
        string='Search window before (days)',
        default=90,
        help="How many days before the bank date the engine looks for open items "
             "(invoices, bills, payments) to suggest.",
    )
    gzc_janela_depois = fields.Integer(
        string='Search window after (days)',
        default=30,
        help="How many days after the bank date the engine looks for open items.",
    )
    gzc_janela_verde = fields.Integer(
        string='Green window (days)',
        default=10,
        help="An item whose due date is farther than this from the bank date can never be "
             "a green (high confidence) suggestion; at most 'Check'.",
    )
    # --- Ready / batch ----------------------------------------------------
    gzc_teto_pronto = fields.Monetary(
        string='Ready ceiling',
        currency_field='currency_id',
        default=5000.0,
        help="Green suggestions above this amount are shown as 'Check' instead of 'Ready', "
             "so they are never confirmed in batch or automatically.",
    )
    gzc_exigir_parceiro = fields.Boolean(
        string='Require partner for Ready',
        default=True,
        help="When enabled, a suggestion is 'Ready' only if the partner is known "
             "(on the line, by document number or learned).",
    )
    gzc_lote_max = fields.Integer(
        string='Maximum batch size',
        default=200,
        help="Maximum number of lines confirmed in one batch action.",
    )
    gzc_precisao_min = fields.Float(
        string='Minimum green precision (%)',
        default=98.0,
        digits=(16, 1),
        help="If the precision of green suggestions over the last 30 days falls below this "
             "value, batch confirmation and automatic rules are switched off for the company "
             "(circuit breaker).",
    )
    gzc_disjuntor_min = fields.Integer(
        string='Circuit breaker minimum decisions',
        default=50,
        help="The circuit breaker only evaluates the precision after this many decisions "
             "in the last 30 days, to avoid false alarms.",
    )
    gzc_disjuntor_ativo = fields.Boolean(
        string='Circuit breaker tripped',
        readonly=True,
        copy=False,
        help="Set by the daily circuit breaker job. While set, batch confirmation and "
             "automatic rules are blocked for this company.",
    )
    # --- Complete queue (CONC12) -------------------------------------------
    gzc_completar_para_fechar = fields.Boolean(
        string='Close the month only with the Complete queue empty',
        help="When enabled, the month-end closing (if installed) does not close a month that "
             "still has reconciled bank lines whose posting lacks the product or the partner "
             "('Complete' tab of the Reconcile screen).",
    )
    # --- Difference accounts ----------------------------------------------
    gzc_conta_tarifa_id = fields.Many2one(
        'account.account', string='Bank fees account', check_company=True,
        help="Expense account used when a difference is a bank fee charged on the transaction.",
    )
    gzc_conta_juros_pagos_id = fields.Many2one(
        'account.account', string='Interest paid account', check_company=True,
        help="Expense account for late-payment interest or fines you paid "
             "(bank amount larger than the bill).",
    )
    gzc_conta_juros_recebidos_id = fields.Many2one(
        'account.account', string='Interest received account', check_company=True,
        help="Income account for late-payment interest or fines your customer paid "
             "(bank amount larger than the invoice).",
    )
    gzc_conta_desconto_concedido_id = fields.Many2one(
        'account.account', string='Discount granted account', check_company=True,
        help="Expense account for discounts granted to customers "
             "(bank amount smaller than the invoice).",
    )
    gzc_conta_desconto_obtido_id = fields.Many2one(
        'account.account', string='Discount obtained account', check_company=True,
        help="Income account for discounts obtained from vendors "
             "(bank amount smaller than the bill).",
    )
    gzc_conta_arredondamento_id = fields.Many2one(
        'account.account', string='Rounding account', check_company=True,
        help="Account for tiny rounding differences (cents) that are not a fee, "
             "interest or discount.",
    )

    _GZC_CONTAS = ('gzc_conta_tarifa_id', 'gzc_conta_juros_pagos_id',
                   'gzc_conta_juros_recebidos_id', 'gzc_conta_desconto_concedido_id',
                   'gzc_conta_desconto_obtido_id', 'gzc_conta_arredondamento_id')

    @api.constrains(*_GZC_CONTAS)
    def _check_gzc_contas_empresa(self):
        # res.company has no _check_company_auto: enforce check_company explicitly.
        self._check_company(fnames=list(self._GZC_CONTAS))

    @api.constrains('gzc_tol_valor', 'gzc_dif_abs', 'gzc_dif_pct', 'gzc_janela_antes',
                    'gzc_janela_depois', 'gzc_janela_verde', 'gzc_teto_pronto',
                    'gzc_lote_max', 'gzc_precisao_min', 'gzc_disjuntor_min')
    def _check_gzc_politica(self):
        for company in self:
            if min(company.gzc_tol_valor, company.gzc_dif_abs, company.gzc_dif_pct,
                   company.gzc_teto_pronto) < 0:
                raise ValidationError(self.env._(
                    "Reconciliation policy of %(company)s: tolerances, differences and the Ready "
                    "ceiling cannot be negative. Enter zero or a positive value.",
                    company=company.display_name))
            if min(company.gzc_janela_antes, company.gzc_janela_depois,
                   company.gzc_janela_verde, company.gzc_disjuntor_min) < 0:
                raise ValidationError(self.env._(
                    "Reconciliation policy of %(company)s: day windows and the circuit breaker "
                    "minimum cannot be negative. Enter zero or a positive value.", company=company.display_name))
            if not 1 <= company.gzc_lote_max <= 1000:
                raise ValidationError(self.env._(
                    "Reconciliation policy of %(company)s: the maximum batch size must be "
                    "between 1 and 1000. Correct the value.", company=company.display_name))
            if not 0 <= company.gzc_precisao_min <= 100:
                raise ValidationError(self.env._(
                    "Reconciliation policy of %(company)s: the minimum precision is a "
                    "percentage between 0 and 100. Correct the value.", company=company.display_name))
