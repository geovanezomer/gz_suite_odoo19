# -*- coding: utf-8 -*-
"""Qual campo da NFS-e cada imposto alimenta (02/10/2026).

As retenções federais de ICARÁ e GPR estão no grupo "ISS" — pelo grupo, a
retenção de IRRF viraria ISS; pelo nome, "COFINS Retida" e "PIS Retido" já
divergem no gênero. Um campo TÉCNICO e explícito, preenchido uma vez pela
migração e depois editável no imposto, é a única identificação estável.
"""
from odoo import fields, models

TRIBUTOS_NFSE = [
    ("iss", "ISS"),
    ("pis", "PIS (apuração própria)"),
    ("cofins", "COFINS (apuração própria)"),
    ("pis_ret", "PIS retido pelo tomador"),
    ("cofins_ret", "COFINS retida pelo tomador"),
    ("csll_ret", "CSLL retida pelo tomador"),
    ("irrf_ret", "IRRF retido pelo tomador"),
    ("cp_ret", "INSS (contribuição previdenciária) retido"),
    # Reforma 2027 (RT27 E3): CBS e IBS "por fora" do serviço — entram no total da nota
    # (vTotNF), não na base nem nas retenções.
    ("cbs", "CBS"),
    ("ibs_uf", "IBS estadual"),
    ("ibs_mun", "IBS municipal"),
    ("nenhum", "Não vai para a NFS-e"),
]


class AccountTaxNfse(models.Model):
    _inherit = "account.tax"

    gz_nfse_tributo = fields.Selection(
        TRIBUTOS_NFSE, string="Tributo na NFS-e",
        help="Em que campo da NFS-e Nacional este imposto entra. As retenções federais "
             "vão somadas em vRetCSLL (PIS + COFINS + CSLL) e vRetIRRF; o PIS e a COFINS "
             "próprios, em vPis e vCofins. Em branco, o imposto não alimenta a nota.")
