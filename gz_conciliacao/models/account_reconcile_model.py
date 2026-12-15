# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from ..motor import normalizar
from . import _selecoes

GRUPO_GESTOR = 'gz_conciliacao.group_gzc_gestor'
#: Text conditions: the only fields whose change re-checks the "generic rule" criterion of a
#: non-Manager (V31, audit B-7). Changing the account/lines of an old generic rule does not
#: change what it matches, so it stays allowed.
CAMPOS_TEXTO = frozenset({'match_label', 'match_label_param', 'gzc_documento',
                          'match_partner_ids'})
#: What a rule matches or fills in: a non-Manager changing any of these withdraws the
#: Manager's approval (V29, audit N-1); a Manager changing them approves the result.
CAMPOS_APROVACAO = CAMPOS_TEXTO | {'match_amount', 'match_amount_min', 'match_amount_max',
                                   'match_journal_ids', 'gzc_sentido', 'trigger', 'line_ids'}


def _usuario_e_gestor(env):
    return env.su or env.user.has_group(GRUPO_GESTOR)


class AccountReconcileModel(models.Model):
    """Native reconciliation model used as the rule store (decisao_admin D7, D10, §2.2).

    * ``trigger`` (core: ``manual`` / ``auto_reconcile``) is reused:
      ``auto_reconcile`` means "may be applied without a click when green and
      inside the policy". Only a Manager may create such a rule, switch a rule
      to it, or edit a rule (or its lines) that is automatic.
    * Audit M-2 (V24), enforced by the model, not only by ``gzc.api``: the same holds for a
      rule whose outcome is Ready (``gzc_destino='pronto'``: confirmed in batch without a
      look), and deleting a Ready or automatic rule needs a Manager too. A non-Manager cannot
      save a *generic* rule (``services.regras.generica``: the text alone does not identify
      who was paid); the ready-made Brazilian rules are exempt through the module's internal,
      non-forgeable context (``services.canais``). Rules the engine never proposes (no
      condition, e.g. the chart's "Internal Transfers") are not checked.
    * Rules with taxes on a line are ignored by the engine in Phase 1
      (``gzc_usa_imposto``).
    * Audit N-1 (V29): a regex typed by a non-Manager is judged by its behaviour
      (``services.regras.regex_generica``), and a partner-mapping rule only lets the
      engine reach green once a Manager approved it (``gzc_aprovada_por_id``: set when a
      Manager creates or edits the rule, or with "Approve"; cleared when a non-Manager
      changes what it matches). Until then the lines it identifies stay "Check" at most.
    """
    _inherit = 'account.reconcile.model'

    gzc_sentido = fields.Selection(
        _selecoes.SENTIDOS_REGRA, string='Direction', required=True, default='ambos',
        help="Apply the rule to incoming money, outgoing money or both.")
    gzc_documento = fields.Char(
        string='Tax ID (CNPJ/CPF)',
        help="Apply only when this CNPJ/CPF appears in the bank text. Stored without "
             "punctuation; the check digits must be valid.")
    gzc_destino = fields.Selection(
        [('sugerir', 'Suggest'), ('pronto', 'Ready')],
        string='Outcome', required=True, default='sugerir',
        help="Suggest: the line shows the proposal for review. Ready: the proposal can be "
             "confirmed in batch when it is green and inside the policy. Automatic "
             "application is the 'Automated' trigger and needs a Manager.")
    gzc_usa_imposto = fields.Boolean(
        string='Uses taxes', compute='_compute_gzc_usa_imposto', store=True,
        help="A line of this rule has taxes. Taxes on direct posting arrive in Phase 2: "
             "until then the reconciliation engine ignores this rule.")
    gzc_disparos_30d = fields.Integer(
        string='Uses (30 days)', compute='_compute_gzc_metricas_30d',
        help="Reconciliation decisions proposed by this rule in the last 30 days.")
    gzc_precisao_30d = fields.Float(
        string='Precision (30 days)', compute='_compute_gzc_metricas_30d', digits=(16, 1),
        help="Share (%) of the rule's proposals in the last 30 days that were accepted "
             "as proposed and not undone.")

    gzc_aprovada_por_id = fields.Many2one(
        'res.users', string='Approved by', readonly=True, copy=False,
        help="Manager who approved the rule. A partner-mapping rule that a non-Manager "
             "created or changed never makes a line Ready until a Manager approves it.")

    gzc_chave = fields.Char(
        string='Creation key', copy=False, readonly=True,
        help="Technical: client key of the save that created this rule (idempotency), or "
             "'regra_br:<code>' for the ready-made Brazilian rules.")

    _gzc_chave_unica = models.UniqueIndex(
        "(company_id, gzc_chave) WHERE gzc_chave IS NOT NULL",
        "This rule was already created in this company (same creation key).",
    )

    @api.depends('gzc_documento')
    def _compute_can_be_proposed(self):
        """A CNPJ/CPF is a condition too: ``motor.regras.casa`` treats it as one, and
        ``services.contexto.regras_empresa`` only loads rules that can be proposed."""
        super()._compute_can_be_proposed()
        for regra in self:
            if not regra.can_be_proposed and not regra.mapped_partner_id and regra.gzc_documento:
                regra.can_be_proposed = True

    def action_gzc_regras_br(self):
        """List action helper: activate the ready-made Brazilian rules in the current company."""
        return self.env['res.config.settings']._gzc_notificar_regras_br(self.env.company)

    @api.depends('line_ids.tax_ids')
    def _compute_gzc_usa_imposto(self):
        for regra in self:
            regra.gzc_usa_imposto = bool(regra.line_ids.tax_ids)

    def _compute_gzc_metricas_30d(self):
        """Counters from ``gzc.decisao`` (one ``_read_group``, legacy channel excluded).

        uses      = decisions with this rule whose outcome is not ``desfeita``;
        precision = (accepted − undo records) / uses × 100.
        """
        desde = fields.Datetime.now() - timedelta(days=30)
        ids = [i for i in self.ids if isinstance(i, int)]
        grupos = self.env['gzc.decisao']._read_group(
            [('regra_id', 'in', ids), ('create_date', '>=', desde), ('canal', '!=', 'legado')],
            ['regra_id', 'resultado'], ['__count'],
        ) if ids else []
        contagem = {}
        for regra, resultado, n in grupos:
            contagem.setdefault(regra.id, {})[resultado] = n
        for regra in self:
            dados = contagem.get(regra._origin.id, {})
            desfeitas = dados.pop('desfeita', 0)
            usos = sum(dados.values())
            aceitas = max(dados.get('aceitou', 0) - desfeitas, 0)
            regra.gzc_disparos_30d = usos
            regra.gzc_precisao_30d = (100.0 * aceitas / usos) if usos else 0.0

    # --- Document normalization -----------------------------------------
    @api.model
    def _gzc_normalizar_vals(self, vals):
        if vals.get('gzc_documento'):
            vals['gzc_documento'] = normalizar.limpar_documento(vals['gzc_documento'])
        return vals

    @api.constrains('gzc_documento')
    def _check_gzc_documento(self):
        for regra in self:
            if regra.gzc_documento and not normalizar.documento_valido(regra.gzc_documento):
                raise ValidationError(self.env._(
                    "Rule %(rule)s: %(doc)s is not a valid CNPJ or CPF. Check the digits or "
                    "leave the field empty.", rule=regra.display_name, doc=regra.gzc_documento))

    # --- Automatic and Ready rules are a Manager decision ----------------
    def _gzc_checar_automatica(self):
        if _usuario_e_gestor(self.env):
            return
        automaticas = self.filtered(lambda r: r.trigger == 'auto_reconcile')
        if automaticas:
            raise AccessError(self.env._(
                "Only a Bank Reconciliation Manager can create, enable or edit automated rules "
                "(%(rules)s). Keep the rule manual, or ask a Manager to enable it.",
                rules=", ".join(automaticas.mapped('display_name'))))
        prontas = self.filtered(lambda r: r.gzc_destino == 'pronto')
        if prontas:
            raise AccessError(self.env._(
                "Only a Bank Reconciliation Manager can create, edit or delete rules whose "
                "outcome is Ready (%(rules)s): their lines are confirmed in batch. Keep the "
                "outcome as Suggest, or ask a Manager.",
                rules=", ".join(prontas.mapped('display_name'))))

    def _gzc_checar_generica(self):
        """A non-Manager never saves a rule that does not identify the counterparty."""
        from ..services import canais   # lazy: services/ define models of their own
        if _usuario_e_gestor(self.env) or canais.regras_internas(self.env):
            return
        from ..services.regras import generica
        for regra in self:
            if not (regra.can_be_proposed or regra.mapped_partner_id):
                continue   # never proposed by the engine (no condition)
            if generica(regra.match_label or '', regra.match_label_param or '',
                        regra.gzc_documento, regra.match_partner_ids.ids):
                raise ValidationError(self.env._(
                    "Rule %(rule)s is too generic: the bank text alone (e.g. \"PIX ENVIADO\") "
                    "does not identify who was paid. Add a distinctive word of the name, the "
                    "CNPJ/CPF or a partner, or ask a Manager.", rule=regra.display_name))

    # --- Manager approval (V29) -----------------------------------------
    def _gzc_aprovacao_nos_vals(self, vals, criando):
        """``gzc_aprovada_por_id`` is never typed: it follows who created/changed the rule."""
        gestor = _usuario_e_gestor(self.env)
        if 'gzc_aprovada_por_id' in vals and not gestor:
            raise AccessError(self.env._(
                "This action needs the Reconciliation Manager role. Ask a Manager to do it or to "
                "grant you the role."))
        if criando:
            vals['gzc_aprovada_por_id'] = self.env.uid if gestor else False
        elif CAMPOS_APROVACAO & set(vals):
            if not gestor:
                vals['gzc_aprovada_por_id'] = False
            elif not self.env.su and 'gzc_aprovada_por_id' not in vals:
                vals['gzc_aprovada_por_id'] = self.env.uid
        return vals

    def action_gzc_aprovar(self):
        """Manager: approve the rules (a partner-mapping rule may then lead to Ready)."""
        if not _usuario_e_gestor(self.env):
            raise AccessError(self.env._(
                "This action needs the Reconciliation Manager role. Ask a Manager to do it or to "
                "grant you the role."))
        self.write({'gzc_aprovada_por_id': self.env.uid})
        return True

    def _gzc_revogar_aprovacao(self):
        """A non-Manager changed a line of the rule: the approval no longer holds."""
        if _usuario_e_gestor(self.env):
            return
        aprovadas = self.filtered('gzc_aprovada_por_id')
        if aprovadas:
            # sudo: the approval field is not the user's to write; it is only cleared here.
            aprovadas.sudo().write({'gzc_aprovada_por_id': False})

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._gzc_normalizar_vals(vals)
            self._gzc_aprovacao_nos_vals(vals, criando=True)
        regras = super().create(vals_list)
        regras._gzc_checar_automatica()
        regras._gzc_checar_generica()
        return regras

    def write(self, vals):
        # Editing an automated or Ready rule (even to switch it back) is a
        # Manager decision: check the state before and after the write.
        self._gzc_checar_automatica()
        vals = self._gzc_aprovacao_nos_vals(self._gzc_normalizar_vals(dict(vals)), criando=False)
        res = super().write(vals)
        self._gzc_checar_automatica()
        if CAMPOS_TEXTO & set(vals):
            self._gzc_checar_generica()
        return res

    def unlink(self):
        self._gzc_checar_automatica()
        return super().unlink()


class AccountReconcileModelLine(models.Model):
    _inherit = 'account.reconcile.model.line'

    gzc_product_id = fields.Many2one(
        'product.product', string='Product', check_company=True, ondelete='set null',
        help="Optional product written on the journal item created by this rule line.")

    def _gzc_checar_automatica(self):
        self.model_id._gzc_checar_automatica()

    @api.model_create_multi
    def create(self, vals_list):
        linhas = super().create(vals_list)
        linhas._gzc_checar_automatica()
        linhas.model_id._gzc_revogar_aprovacao()
        return linhas

    def write(self, vals):
        self._gzc_checar_automatica()
        res = super().write(vals)
        self._gzc_checar_automatica()
        self.model_id._gzc_revogar_aprovacao()
        return res

    def unlink(self):
        self._gzc_checar_automatica()
        self.model_id._gzc_revogar_aprovacao()
        return super().unlink()
