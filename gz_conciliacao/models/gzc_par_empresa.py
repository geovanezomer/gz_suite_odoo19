# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..motor import normalizar


class GzcParEmpresa(models.Model):
    """Intercompany pair: how ``company_id`` books a transfer with ``company_par_id``.

    A transfer between group companies is booked as one side in each
    statement-line move, against the intercompany (loan) account of the pair
    — never a cross-company ``reconcile()`` (decisao_admin D8, §3.7 item 8).

    Activation rule ("the inverse pair must exist to activate"), interpreted as:

    * an **active** pair A→B requires the pair B→A to exist **and be active**;
    * an **inactive** pair A→B cannot leave B→A active alone.

    Both directions are therefore switched on and off together: create them
    inactive (the default) and use *Activate* (``action_ativar``), which
    writes both directions in one call, or create both already active in a
    single ``create`` call (constraints run after the whole batch). The
    inverse lookup uses ``sudo`` only to test existence/state: the Manager
    may not have the other company selected in the company switcher.

    ``company_par_id`` is deliberately **not** ``check_company``: the pair
    points to another company by design.
    """
    _name = 'gzc.par.empresa'
    _description = 'Intercompany pair'
    _order = 'company_id, company_par_id'
    _check_company_auto = True

    active = fields.Boolean(default=False,
                            help="Pairs are activated together with their inverse pair.")
    company_id = fields.Many2one('res.company', string='Company', required=True, index=True,
                                 default=lambda self: self.env.company)
    company_par_id = fields.Many2one(
        'res.company', string='Other company', required=True, ondelete='cascade',
        help="The group company on the other side of the transfers.")
    account_id = fields.Many2one(
        'account.account', string='Intercompany account', required=True, check_company=True,
        help="Account of this company that receives the transfers to/from the other "
             "company (intercompany loan / current account). Reconcilable or not.")
    partner_id = fields.Many2one(
        'res.partner', string='Partner', compute='_compute_partner_id', store=True,
        readonly=False, precompute=True,
        help="Partner representing the other company in this company's entries. "
             "Defaults to the other company's partner.")
    documento_raiz = fields.Char(
        string='Tax ID root', compute='_compute_documento_raiz', store=True, index=True,
        help="First 8 positions of the other company's CNPJ: the engine uses it to recognise "
             "group transfers in the bank text.")

    _par_unico = models.UniqueIndex(
        "(company_id, company_par_id)",
        "There is already a pair for these two companies.",
    )
    _empresas_diferentes = models.Constraint(
        "CHECK (company_id <> company_par_id)",
        "A company cannot be paired with itself.",
    )

    @api.depends('company_par_id')
    def _compute_partner_id(self):
        for par in self:
            if not par.partner_id or par.partner_id == par._origin.company_par_id.partner_id:
                par.partner_id = par.company_par_id.partner_id

    @api.depends('company_par_id.vat')
    def _compute_documento_raiz(self):
        for par in self:
            par.documento_raiz = normalizar.raiz_cnpj(par.company_par_id.vat or '') or False

    def _gzc_inverso(self):
        """Inverse pair (B→A) of a single pair, ignoring access rules and ``active``."""
        self.ensure_one()
        return self.sudo().with_context(active_test=False).search([
            ('company_id', '=', self.company_par_id.id),
            ('company_par_id', '=', self.company_id.id),
        ], limit=1)

    @api.constrains('active', 'company_id', 'company_par_id')
    def _check_par_inverso(self):
        for par in self:
            inverso = par._gzc_inverso()
            if par.active and not (inverso and inverso.active):
                raise ValidationError(self.env._(
                    "The pair %(a)s → %(b)s can only be active together with the inverse pair "
                    "%(b)s → %(a)s. Create the inverse pair (with its intercompany account in "
                    "%(b)s) and activate both with the Activate button.",
                    a=par.company_id.display_name, b=par.company_par_id.display_name))
            if not par.active and inverso.active:
                raise ValidationError(self.env._(
                    "The pair %(b)s → %(a)s is still active. Deactivate both directions "
                    "together with the Deactivate button.",
                    a=par.company_id.display_name, b=par.company_par_id.display_name))

    def _gzc_com_inversos(self):
        pares = self
        for par in self:
            inverso = par._gzc_inverso()
            if not inverso:
                raise ValidationError(self.env._(
                    "The inverse pair %(b)s → %(a)s does not exist yet. Create it first, with "
                    "its intercompany account in %(b)s.",
                    a=par.company_id.display_name, b=par.company_par_id.display_name))
            if inverso.company_id not in self.env.companies:
                raise ValidationError(self.env._(
                    "Select %(b)s in the company switcher too: both directions of the pair are "
                    "changed together.", b=inverso.company_id.display_name))
            pares |= inverso.sudo(False)
        return pares

    def action_ativar(self):
        """Activate the selected pairs together with their inverse pairs."""
        self._gzc_com_inversos().write({'active': True})
        return True

    def action_desativar(self):
        """Deactivate the selected pairs together with their inverse pairs."""
        self._gzc_com_inversos().write({'active': False})
        return True
