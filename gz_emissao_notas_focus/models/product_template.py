# -*- coding: utf-8 -*-
"""
Vincula um Perfil Fiscal (template) a cada Produto/Serviço.
Assim, ao adicionar a linha na fatura, os dados fiscais (código
serviço, CNAE, natureza operação) são preenchidos automaticamente
— exatamente como o Odoo já faz com impostos (taxes_id) no produto.
"""
from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    l10n_br_fiscal_profile_id = fields.Many2one(
        "l10n_br.fiscal.service.profile",
        string="Perfil Fiscal (NFS-e)",
        help="Template de dados fiscais aplicado automaticamente às "
             "faturas que usarem este produto/serviço.",
    )
