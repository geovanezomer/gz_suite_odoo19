# -*- coding: utf-8 -*-
"""Tela de configuração fiscal em Contabilidade > Configurações."""
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    l10n_br_fiscal_api_token = fields.Char(
        related="company_id.l10n_br_fiscal_api_token",
        readonly=False,
    )
    l10n_br_fiscal_environment = fields.Selection(
        related="company_id.l10n_br_fiscal_environment",
        readonly=False,
    )
    l10n_br_inscricao_municipal = fields.Char(
        related="company_id.l10n_br_inscricao_municipal",
        readonly=False,
    )
    l10n_br_fiscal_send_inscricao_municipal = fields.Boolean(
        related="company_id.l10n_br_fiscal_send_inscricao_municipal",
        readonly=False,
    )
    l10n_br_customize_other_info_tab = fields.Boolean(
        related="company_id.l10n_br_customize_other_info_tab",
        readonly=False,
    )
    l10n_br_dps_serie = fields.Integer(
        related="company_id.l10n_br_dps_serie",
        readonly=False)
    l10n_br_dps_proximo_numero = fields.Integer(
        related="company_id.l10n_br_dps_proximo_numero",
        readonly=False)
    l10n_br_cnae_default = fields.Char(
        related="company_id.l10n_br_cnae_default",
        readonly=False,
    )
    l10n_br_tax_regime = fields.Selection(
        related="company_id.l10n_br_tax_regime",
        readonly=False,
    )
    l10n_br_city_ibge_code = fields.Char(
        related="company_id.l10n_br_city_ibge_code",
        readonly=False,
    )
    l10n_br_regime_especial = fields.Selection(
        related="company_id.l10n_br_regime_especial",
        readonly=False,
    )

    def action_gz_registrar_gatilho_focus(self):
        """Registra o aviso da Focus para a empresa ATIVA."""
        self.ensure_one()
        self.execute()
        return self.env.company.action_gz_registrar_gatilho_focus()

    def action_testar_conexao_focus(self):
        """Testa a conexão da empresa ativa.

        Salva antes de testar, para usar o que está na tela. A lógica em si
        vive em res.company, já que num cenário multiempresa cada CNPJ tem
        token próprio.
        """
        self.ensure_one()
        self.execute()
        return self.env.company.action_testar_conexao_focus()
