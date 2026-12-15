# -*- coding: utf-8 -*-
# Copyright (C) 2025 GZ Consultoria de Negócios & Investimentos
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Estende wl.sequence com um novo trigger_type: 'consulta_finalizada'.
# Permite criar sequências de drip (recall, NPS, aniversário de
# tratamento) que se inscrevem automaticamente quando o atendimento
# clínico é finalizado.
#
# A inscrição usa _auto_enroll_partner() — o mesmo mecanismo de
# sale.order e account.move — porque gz.clinica.paciente É res.partner.

from odoo import fields, models


class WlSequence(models.Model):
    _inherit = "wl.sequence"

    trigger_type = fields.Selection(
        selection_add=[
            ("consulta_finalizada", "Quando uma consulta for finalizada"),
        ],
        ondelete={"consulta_finalizada": "set default"},
    )
