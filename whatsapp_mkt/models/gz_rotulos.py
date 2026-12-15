# -*- coding: utf-8 -*-
"""Nome de exibição dos modelos sem campo `name` (26/09/2026).

Sem isto o Odoo mostrava o nome TÉCNICO ("modelo,id") em todo campo
que apontava para o registro, no breadcrumb e no chatter.
"""
from odoo import api, models


def _gz_rotulo_local(rec, campos, prefixo=None):
    """Cópia mínima de gz_base.rotulo.gz_rotulo: este módulo não depende
    do gz_base (26/09/2026)."""
    from odoo import fields as _f
    partes = [prefixo] if prefixo else []
    for nome in campos:
        campo = rec._fields.get(nome)
        valor = rec[nome] if campo else False
        if not campo or campo.type == "boolean" or valor in (False, None, ""):
            continue
        if campo.type == "many2one":
            texto = valor.display_name
        elif campo.type == "date":
            texto = valor.strftime("%d/%m/%Y")
        elif campo.type == "datetime":
            texto = _f.Datetime.context_timestamp(rec, valor).strftime("%d/%m/%Y %H:%M")
        else:
            texto = str(valor)
        partes.append(texto)
    if len(partes) > (1 if prefixo else 0):
        return " — ".join(partes)
    return "%s (%s)" % (prefixo or rec._description,
                        rec.id if isinstance(rec.id, int) else "novo")


class GzRotuloWlCampaignRecipient(models.Model):
    _inherit = "wl.campaign.recipient"

    @api.depends("partner_id", "phone", "campaign_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = _gz_rotulo_local(rec, ["partner_id", "phone", "campaign_id"])


class GzRotuloWlSequenceEnrollment(models.Model):
    _inherit = "wl.sequence.enrollment"

    @api.depends("sequence_id", "lead_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = _gz_rotulo_local(rec, ["sequence_id", "lead_id"])
