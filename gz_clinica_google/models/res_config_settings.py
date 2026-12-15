# -*- coding: utf-8 -*-
"""Bloco "Agenda externa": situação das credenciais do Google (tarefa T7).

O bloco é do `gz_clinica` (`views/agenda_externa_views.xml`); a ponte só
acrescenta o que depende do `google_calendar`: Client ID e Secret
preenchidos (`res.users._has_setup_credentials`, `google_calendar/models/
res_users.py:181-187`). Eles se configuram em Configurações › Calendário.
"""
from odoo import fields, models


class ResConfigSettingsGoogleEspelho(models.TransientModel):
    _inherit = "res.config.settings"

    gz_google_credenciais_ok = fields.Boolean(
        string="Credenciais do Google preenchidas",
        compute="_compute_gz_google_credenciais_ok",
        help="Client ID e Client Secret do Google preenchidos em "
             "Configurações › Calendário. Depois disso, cada profissional "
             "conecta o próprio Google no Calendário.")

    def _compute_gz_google_credenciais_ok(self):
        preenchidas = self.env["res.users"]._has_setup_credentials()
        for ajustes in self:
            ajustes.gz_google_credenciais_ok = preenchidas
