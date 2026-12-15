# -*- coding: utf-8 -*-
"""Nome de exibição dos modelos sem campo `name` (26/09/2026).

Sem isto o Odoo mostrava o nome TÉCNICO ("modelo,id") em todo campo
que apontava para o registro, no breadcrumb e no chatter.
"""
from odoo import api, models

from odoo.addons.gz_base.rotulo import gz_rotulo


class GzRotuloGzClinicaWhatsappMessage(models.Model):
    _inherit = "gz.clinica.whatsapp.message"

    @api.depends("rule_name", "paciente_nome", "scheduled_at")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["rule_name", "paciente_nome", "scheduled_at"])
