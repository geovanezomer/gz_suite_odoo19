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

    # ── Reforma Tributária 2027 (RT27 E8): o botão e as contas da empresa ATIVA ──
    gz_rt_ativo = fields.Boolean(
        related="company_id.gz_rt_ativo", readonly=False, groups="base.group_system")
    gz_rt_data_inicio = fields.Date(
        related="company_id.gz_rt_data_inicio", readonly=False, groups="base.group_system")
    gz_rt_regime_ibscbs = fields.Selection(related="company_id.gz_rt_regime_ibscbs")
    gz_rt_situacao = fields.Text(related="company_id.gz_rt_situacao")
    gz_rt_conta_cbs_id = fields.Many2one(
        related="company_id.gz_rt_conta_cbs_id", readonly=False,
        groups="account.group_account_manager")
    gz_rt_conta_ibs_uf_id = fields.Many2one(
        related="company_id.gz_rt_conta_ibs_uf_id", readonly=False,
        groups="account.group_account_manager")
    gz_rt_conta_ibs_mun_id = fields.Many2one(
        related="company_id.gz_rt_conta_ibs_mun_id", readonly=False,
        groups="account.group_account_manager")
    gz_rt_conta_cbs_recuperar_id = fields.Many2one(
        related="company_id.gz_rt_conta_cbs_recuperar_id", readonly=False,
        groups="account.group_account_manager")
    gz_rt_conta_ibs_recuperar_id = fields.Many2one(
        related="company_id.gz_rt_conta_ibs_recuperar_id", readonly=False,
        groups="account.group_account_manager")
    gz_rt_conta_arredondamento_id = fields.Many2one(
        related="company_id.gz_rt_conta_arredondamento_id", readonly=False,
        groups="account.group_account_manager")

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
