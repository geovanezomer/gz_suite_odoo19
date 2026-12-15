# -*- coding: utf-8 -*-
from odoo import api, fields, models


class Frequencia(models.Model):
    _name = "gz.clinica.frequencia"
    _description = "Controle de Frequência do Profissional"
    _order = "data desc"

    profissional_id = fields.Many2one(
        "gz.clinica.profissional", string="Profissional", required=True
    )
    data = fields.Date("Data", default=fields.Date.today, required=True)
    hora_entrada = fields.Float("Hora de Entrada")
    hora_saida = fields.Float("Hora de Saída")
    horas_trabalhadas = fields.Float(
        "Horas Trabalhadas", compute="_compute_horas_trabalhadas", store=True
    )
    pacientes_atendidos = fields.Integer(
        "Pacientes Atendidos", compute="_compute_pacientes_atendidos", store=True
    )
    observacoes = fields.Text("Observações")

    _profissional_data_uniq = models.Constraint(
        "unique(profissional_id, data)",
        "Já existe um registro de frequência para este profissional nesta data.",
    )

    @api.depends("hora_entrada", "hora_saida")
    def _compute_horas_trabalhadas(self):
        for rec in self:
            if rec.hora_saida and rec.hora_entrada and rec.hora_saida > rec.hora_entrada:
                rec.horas_trabalhadas = rec.hora_saida - rec.hora_entrada
            else:
                rec.horas_trabalhadas = 0.0

    @api.depends("profissional_id", "data")
    def _compute_pacientes_atendidos(self):
        Consulta = self.env["gz.clinica.consulta"]
        for rec in self:
            if not rec.profissional_id or not rec.data:
                rec.pacientes_atendidos = 0
                continue
            inicio = fields.Datetime.to_datetime(rec.data)
            fim = inicio.replace(hour=23, minute=59, second=59)
            rec.pacientes_atendidos = Consulta.search_count(
                [
                    ("profissional_id", "=", rec.profissional_id.id),
                    ("estado", "=", "finalizada"),
                    ("hora_finalizacao", ">=", inicio),
                    ("hora_finalizacao", "<=", fim),
                ]
            )
