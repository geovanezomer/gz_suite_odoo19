# -*- coding: utf-8 -*-
"""
Perfil Fiscal (Template) — conjunto reutilizável de dados fiscais
para NFS-e (código de serviço, CNAE, natureza da operação, etc).

Permite cadastrar templates como "Consultoria Financeira PJ",
"BPO Financeiro", "Educação Financeira Cooperativas" — e vincular
cada Produto/Serviço a um perfil, ou selecionar diretamente na
fatura. Evita redigitar os mesmos códigos fiscais em toda nota.
"""
from odoo import api, fields, models


class L10nBrFiscalServiceProfile(models.Model):
    _name = "l10n_br.fiscal.service.profile"
    _description = "Perfil Fiscal — Template de Serviço (NFS-e)"
    _order = "name"

    name = fields.Char(
        string="Nome do Template",
        required=True,
        help="Ex: 'Consultoria Financeira PJ', 'BPO Financeiro Mensal'.",
    )
    active = fields.Boolean(default=True)

    service_code = fields.Char(
        string="Código Serviço LC 116",
        required=True,
        help="Ex: 17.09, 01.07.",
    )
    city_tax_code = fields.Char(
        string="Código Tributação Município",
        help="Código conforme tabela do município (opcional — "
             "ignorado por parte das prefeituras).",
    )
    cnae = fields.Char(
        string="CNAE",
        help="Código CNAE de 7 dígitos. Se vazio, usa o CNAE padrão da empresa.",
    )
    natureza_operacao = fields.Selection(
        [
            ("1", "Tributação no município"),
            ("2", "Tributação fora do município"),
            ("3", "Isenção"),
            ("4", "Imune"),
            ("5", "Exigibilidade suspensa - decisão judicial"),
            ("6", "Exigibilidade suspensa - procedimento adm."),
        ],
        string="Natureza da Operação",
        default="1",
    )
    iss_retained_default = fields.Boolean(
        string="ISS Retido por Padrão",
        help="Marque se este tipo de serviço normalmente tem ISS retido "
             "pelo tomador (ex: quando o cliente é órgão público ou "
             "grande empresa optante por retenção).",
    )
    description_template = fields.Text(
        string="Modelo de Discriminação",
        help="Texto padrão para a discriminação do serviço na NFS-e. "
             "Deixe vazio para gerar automaticamente a partir das linhas "
             "da fatura.",
    )
    company_id = fields.Many2one(
        "res.company",
        string="Empresa",
        default=lambda self: self.env.company,
    )

    _name_company_uniq = models.Constraint(
        "unique(name, company_id)",
        "Já existe um perfil fiscal com este nome nesta empresa.",
    )

    # name_get saiu no Odoo 17 — substituído pelo compute de
    # display_name. Sem isto o seletor de perfil fiscal mostrava só o
    # nome, sem o código de serviço, que é justamente o que distingue
    # dois perfis parecidos na hora de escolher.
    @api.depends("name", "service_code")
    def _compute_display_name(self):
        for profile in self:
            profile.display_name = (
                f"{profile.name} ({profile.service_code})"
                if profile.service_code else (profile.name or ""))
