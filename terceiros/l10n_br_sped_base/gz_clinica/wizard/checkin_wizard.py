# -*- coding: utf-8 -*-
from odoo import fields, models


class CheckinWizard(models.TransientModel):
    _name = "gz.clinica.checkin.wizard"
    _description = "Assistente de Check-in"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", required=True
    )
    paciente_id = fields.Many2one(
        related="consulta_id.paciente_id", string="Paciente"
    )
    profissional_id = fields.Many2one(
        related="consulta_id.profissional_id", string="Profissional"
    )
    data_hora_agendada = fields.Datetime(
        related="consulta_id.data_hora", string="Horário Agendado"
    )

    def action_confirmar_checkin(self):
        self.ensure_one()
        self.consulta_id.action_fazer_checkin()
        return {"type": "ir.actions.act_window_close"}
