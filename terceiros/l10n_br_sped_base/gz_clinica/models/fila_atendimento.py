# -*- coding: utf-8 -*-
from odoo import fields, models


class FilaAtendimento(models.Model):
    _name = "gz.clinica.fila"
    _description = "Fila de Atendimento"
    _order = "hora_entrada_fila asc"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", required=True, ondelete="cascade"
    )
    paciente_id = fields.Many2one(
        related="consulta_id.paciente_id", string="Paciente", store=True
    )
    profissional_id = fields.Many2one(
        related="consulta_id.profissional_id", string="Profissional", store=True
    )
    consultorio_id = fields.Many2one(
        related="consulta_id.consultorio_id", string="Consultório", store=True
    )
    tipo_profissional = fields.Selection(
        related="consulta_id.tipo_profissional", store=True
    )

    hora_entrada_fila = fields.Datetime("Entrada na Fila", default=fields.Datetime.now)
    hora_chamada = fields.Datetime("Chamado em")

    estado = fields.Selection(
        [
            ("aguardando", "Aguardando"),
            ("chamado", "Chamado"),
            ("em_atendimento", "Em Atendimento"),
            ("atendido", "Atendido"),
        ],
        string="Status",
        default="aguardando",
    )

    def action_chamar(self):
        for rec in self:
            rec.write({"estado": "chamado", "hora_chamada": fields.Datetime.now()})
            rec.consulta_id.action_chamar_paciente()
