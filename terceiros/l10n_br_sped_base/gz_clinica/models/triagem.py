# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class Triagem(models.Model):
    _name = "gz.clinica.triagem"
    _description = "Triagem"
    _order = "create_date desc"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", required=True, ondelete="cascade"
    )
    paciente_id = fields.Many2one(
        related="consulta_id.paciente_id", string="Paciente", store=True
    )
    profissional_destino_id = fields.Many2one(
        related="consulta_id.profissional_id",
        string="Profissional (destino)",
        store=True,
    )
    responsavel_triagem_id = fields.Many2one(
        "res.users",
        string="Realizada por",
        default=lambda self: self.env.user,
    )
    data_hora = fields.Datetime("Data e Hora da Triagem", default=fields.Datetime.now)

    # ── Sinais Vitais ──
    pressao_sistolica = fields.Integer("PA Sistólica (mmHg)")
    pressao_diastolica = fields.Integer("PA Diastólica (mmHg)")
    frequencia_cardiaca = fields.Integer("Freq. Cardíaca (bpm)")
    frequencia_respiratoria = fields.Integer("Freq. Respiratória (irpm)")
    temperatura = fields.Float("Temperatura (°C)")
    saturacao_o2 = fields.Integer("Saturação O2 (%)")
    peso = fields.Float("Peso (kg)")
    altura = fields.Float("Altura (cm)")
    imc = fields.Float("IMC", compute="_compute_imc", store=True)

    # ── Observações da triagem ──
    queixa_inicial = fields.Text("Queixa Inicial")
    observacoes = fields.Text("Observações da Triagem")

    concluida = fields.Boolean("Concluída", default=False, copy=False)

    @api.depends("peso", "altura")
    def _compute_imc(self):
        for rec in self:
            if rec.peso and rec.altura:
                altura_m = rec.altura / 100.0
                rec.imc = round(rec.peso / (altura_m**2), 2) if altura_m else 0.0
            else:
                rec.imc = 0.0

    def action_concluir_triagem(self):
        for rec in self:
            rec.concluida = True
            rec.consulta_id.action_concluir_triagem()
        return {"type": "ir.actions.act_window_close"}
