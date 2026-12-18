# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    """Settings › Accounting › "Bank Reconciliation": thin ``related`` layer over res.company."""
    _inherit = 'res.config.settings'

    gzc_sigla = fields.Char(related='company_id.gzc_sigla', readonly=False)
    gzc_tol_valor = fields.Monetary(related='company_id.gzc_tol_valor', readonly=False,
                                    currency_field='currency_id')
    gzc_dif_abs = fields.Monetary(related='company_id.gzc_dif_abs', readonly=False,
                                  currency_field='currency_id')
    gzc_dif_pct = fields.Float(related='company_id.gzc_dif_pct', readonly=False)
    gzc_janela_antes = fields.Integer(related='company_id.gzc_janela_antes', readonly=False)
    gzc_janela_depois = fields.Integer(related='company_id.gzc_janela_depois', readonly=False)
    gzc_janela_verde = fields.Integer(related='company_id.gzc_janela_verde', readonly=False)
    gzc_teto_pronto = fields.Monetary(related='company_id.gzc_teto_pronto', readonly=False,
                                      currency_field='currency_id')
    gzc_exigir_parceiro = fields.Boolean(related='company_id.gzc_exigir_parceiro', readonly=False)
    gzc_lote_max = fields.Integer(related='company_id.gzc_lote_max', readonly=False)
    gzc_completar_para_fechar = fields.Boolean(related='company_id.gzc_completar_para_fechar',
                                               readonly=False)
    gzc_precisao_min = fields.Float(related='company_id.gzc_precisao_min', readonly=False)
    gzc_disjuntor_min = fields.Integer(related='company_id.gzc_disjuntor_min', readonly=False)
    gzc_disjuntor_ativo = fields.Boolean(related='company_id.gzc_disjuntor_ativo')
    gzc_conta_tarifa_id = fields.Many2one(related='company_id.gzc_conta_tarifa_id',
                                          readonly=False)
    gzc_conta_juros_pagos_id = fields.Many2one(related='company_id.gzc_conta_juros_pagos_id',
                                               readonly=False)
    gzc_conta_juros_recebidos_id = fields.Many2one(
        related='company_id.gzc_conta_juros_recebidos_id', readonly=False)
    gzc_conta_desconto_concedido_id = fields.Many2one(
        related='company_id.gzc_conta_desconto_concedido_id', readonly=False)
    gzc_conta_desconto_obtido_id = fields.Many2one(
        related='company_id.gzc_conta_desconto_obtido_id', readonly=False)
    gzc_conta_arredondamento_id = fields.Many2one(
        related='company_id.gzc_conta_arredondamento_id', readonly=False)
    gzc_n_pares = fields.Integer(
        string='Company pairs', compute='_compute_gzc_n_pares',
        help="Intercompany pairs of the current company (each direction counts once). "
             "Configure pairs opens the list to create or activate them.")

    def _compute_gzc_n_pares(self):
        Par = self.env['gzc.par.empresa'].with_context(active_test=False)
        for settings in self:
            settings.gzc_n_pares = Par.search_count([('company_id', '=', settings.company_id.id)])

    def action_gzc_abrir_pares(self):
        """Open the company pairs of the current company (inline list is not viable in settings)."""
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id('gz_conciliacao.action_gzc_par_empresa')
        action['domain'] = [('company_id', '=', self.company_id.id)]
        action['context'] = {'default_company_id': self.company_id.id, 'active_test': False}
        return action

    # --- Ready-made rules for Brazilian banks (T11, decisao_admin §2.7) ---------
    @api.model
    def _gzc_notificar_regras_br(self, company):
        """Create the ready-made rules in ``company`` and return a notification."""
        from ..services import regras as svc_regras
        resultado = svc_regras.ativar_regras_br(self.env, company)
        partes = [self.env._("%(n)s rule(s) created in %(company)s.",
                             n=len(resultado['criadas']), company=company.display_name)]
        if resultado['existentes']:
            partes.append(self.env._("Already active, kept as they are: %(nomes)s.",
                                     nomes=", ".join(resultado['existentes'])))
        for pulada in resultado['puladas']:
            partes.append(self.env._(
                "Skipped %(nome)s: no account with code %(codigos)s in this company. Create it, "
                "or set the system parameter gz_conciliacao.regras_br.<rule> with your code.",
                nome=pulada['nome'], codigos=" / ".join(pulada['codigos'])))
        partes.append(self.env._("The rules only suggest; review them in Bank Reconciliation › "
                                 "Rules."))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._("Ready-made rules for Brazilian banks"),
                'message': "\n".join(partes),
                'type': 'warning' if resultado['puladas'] else 'success',
                'sticky': bool(resultado['puladas']),
            },
        }

    def action_gzc_ativar_regras_br(self):
        """Settings button "Activate ready-made rules for Brazilian banks"."""
        self.ensure_one()
        return self._gzc_notificar_regras_br(self.company_id)
