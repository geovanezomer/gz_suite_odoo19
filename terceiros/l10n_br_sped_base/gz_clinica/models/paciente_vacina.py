# -*- coding: utf-8 -*-
from odoo import fields, models


class PacienteVacina(models.Model):
    _name = "gz.clinica.paciente.vacina"
    _description = "Vacina do Paciente"
    _order = "data_aplicacao desc"

    paciente_id = fields.Many2one(
        "gz.clinica.paciente", required=True, ondelete="cascade"
    )
    nome_vacina = fields.Char("Vacina", required=True)
    dose = fields.Char("Dose", help="Ex: 1ª dose, 2ª dose, reforço, dose única")
    data_aplicacao = fields.Date("Data de Aplicação", required=True)
    lote = fields.Char("Lote")
    fabricante = fields.Char("Fabricante")
    local_aplicacao = fields.Char("Local de Aplicação")
    profissional_id = fields.Many2one(
        "gz.clinica.profissional", string="Aplicado por"
    )
    proxima_dose = fields.Date("Data da Próxima Dose")
    observacoes = fields.Text("Observações")
