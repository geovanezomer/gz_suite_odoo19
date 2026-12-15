# -*- coding: utf-8 -*-
from odoo import fields, models


class PacienteVacina(models.Model):
    _name = "gz.clinica.paciente.vacina"
    _description = "Vacina do Paciente"
    _order = "data_aplicacao desc"

    paciente_id = fields.Many2one(
        "res.partner", required=True, ondelete="cascade",
        domain=[("is_paciente", "=", True)],
    )
    nome_vacina = fields.Char("Vacina", required=True, help="Nome da vacina.")
    dose = fields.Char("Dose", help="Ex: 1ª dose, 2ª dose, reforço, dose única")
    data_aplicacao = fields.Date("Data de Aplicação", required=True, help="Data em que foi aplicada.")
    lote = fields.Char("Lote", help="Lote do frasco — necessário em caso de recall.")
    fabricante = fields.Char("Fabricante", help="Laboratório fabricante.")
    local_aplicacao = fields.Char("Local de Aplicação", help="Onde foi aplicada (unidade ou local do corpo).")
    profissional_id = fields.Many2one(
        "hr.employee", string="Aplicado por", help="Quem aplicou.")
    proxima_dose = fields.Date("Data da Próxima Dose", help="Quando tomar a próxima dose.")
    observacoes = fields.Text("Observações", help="Reações ou observações.")
