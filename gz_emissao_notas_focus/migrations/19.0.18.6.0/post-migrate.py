# -*- coding: utf-8 -*-
"""Regime da DPS e o campo técnico dos impostos (02/10/2026).

1. regime especial: a lista era a do padrão MUNICIPAL (ABRASF), com os mesmos
   números significando outra coisa no padrão NACIONAL. Converte pelo
   SIGNIFICADO; vazio vira "0 — Nenhum" (o regEspTrib é obrigatório).
2. apuração do Simples: limpa nas empresas FORA do Simples (ICARÁ e GPR
   tinham "1" gravado).
3. "Tributo na NFS-e": preenche nos impostos de venda pelo nome, uma vez,
   só onde está vazio — e registra cada decisão no log, para conferência.
"""
import logging
import re

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

# ABRASF (valor antigo) -> NFS-e Nacional, pelo significado.
ABRASF_PARA_NACIONAL = {
    "1": "3",   # Microempresa Municipal
    "2": "2",   # Estimativa
    "3": "6",   # Sociedade de Profissionais
    "4": "1",   # Cooperativa -> Ato Cooperado
    "5": "0",   # MEI: no nacional é o opSimpNac, não regime especial
    "6": "0",   # ME/EPP: idem
}

REGRAS = (   # (padrão no nome, tributo) — a primeira que casar vence
    (r"\bpis\b.*\bretid", "pis_ret"),
    (r"\bcofins\b.*\bretid", "cofins_ret"),
    (r"\bcsll\b.*\bretid", "csll_ret"),
    (r"\b(irrf|irpj)\b|\bir\b.*\bretid", "irrf_ret"),
    (r"\b(inss|cp)\b.*\bretid", "cp_ret"),
    (r"\biss\b", "iss"),
    (r"\bpis\b", "pis"),
    (r"\bcofins\b", "cofins"),
)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for antigo, novo in ABRASF_PARA_NACIONAL.items():
        cr.execute("UPDATE res_company SET l10n_br_regime_especial = %s "
                   "WHERE l10n_br_regime_especial = %s AND %s <> %s", (novo, antigo, antigo, novo))
    cr.execute("UPDATE res_company SET l10n_br_regime_especial = '0' "
               "WHERE l10n_br_regime_especial IS NULL OR l10n_br_regime_especial = ''")
    cr.execute("UPDATE res_company SET l10n_br_regime_apuracao_sn = NULL "
               "WHERE coalesce(l10n_br_tax_regime, '') NOT IN ('simples', 'mei') "
               "AND l10n_br_regime_apuracao_sn IS NOT NULL")
    _logger.info("GZ fiscal: apuração do Simples limpa em %s empresa(s) fora do Simples.",
                 cr.rowcount)

    impostos = env["account.tax"].with_context(active_test=False).search(
        [("type_tax_use", "=", "sale"), ("gz_nfse_tributo", "=", False)])
    for imposto in impostos:
        nome = (imposto.name or "").lower()
        for padrao, tributo in REGRAS:
            if re.search(padrao, nome):
                imposto.gz_nfse_tributo = tributo
                _logger.info("GZ fiscal: imposto %s \"%s\" (%s) -> %s", imposto.id, imposto.name,
                             imposto.company_id.name, tributo)
                break
        else:
            _logger.info("GZ fiscal: imposto %s \"%s\" (%s) sem tributo na NFS-e",
                         imposto.id, imposto.name, imposto.company_id.name)
