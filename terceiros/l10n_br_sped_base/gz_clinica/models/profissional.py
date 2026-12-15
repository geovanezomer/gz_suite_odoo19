# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class Profissional(models.Model):
    _name = "gz.clinica.profissional"
    _description = "Profissional de Saúde"
    _inherits = {"res.partner": "partner_id"}
    _inherit = ["mail.thread"]
    _order = "name"

    partner_id = fields.Many2one(
        "res.partner", string="Contato", required=True, ondelete="cascade"
    )

    tipo = fields.Selection(
        [
            ("medico", "Médico"),
            ("dentista", "Dentista"),
            ("enfermeiro", "Enfermeiro(a)"),
            ("tecnico", "Técnico(a)"),
        ],
        string="Tipo de Profissional",
        required=True,
        default="medico",
        tracking=True,
    )
    registro_conselho = fields.Char(
        "Registro no Conselho",
        help="CRM (médico), CRO (dentista), COREN (enfermagem), etc.",
    )
    especialidade_id = fields.Many2one(
        "gz.clinica.especialidade", string="Especialidade"
    )
    consultorio_id = fields.Many2one(
        "gz.clinica.consultorio", string="Consultório Padrão"
    )
    valor_consulta = fields.Monetary("Valor da Consulta")
    currency_id = fields.Many2one(
        "res.currency", default=lambda self: self.env.company.currency_id
    )
    user_id = fields.Many2one(
        "res.users",
        string="Usuário do Sistema",
        help="Vincule ao usuário que faz login no Odoo, para filtrar 'Meus Atendimentos'.",
    )
    ativo_profissional = fields.Boolean("Ativo", default=True)

    disponibilidade_ids = fields.One2many(
        "gz.clinica.profissional.disponibilidade",
        "profissional_id",
        string="Disponibilidade",
    )
    consulta_ids = fields.One2many(
        "gz.clinica.consulta", "profissional_id", string="Consultas"
    )
    frequencia_ids = fields.One2many(
        "gz.clinica.frequencia", "profissional_id", string="Frequência"
    )

    consulta_count = fields.Integer(compute="_compute_consulta_count")

    def _compute_consulta_count(self):
        for rec in self:
            rec.consulta_count = len(rec.consulta_ids)

    def action_ver_consultas(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Consultas"),
            "res_model": "gz.clinica.consulta",
            "view_mode": "list,form",
            "domain": [("profissional_id", "=", self.id)],
        }


class ProfissionalDisponibilidade(models.Model):
    _name = "gz.clinica.profissional.disponibilidade"
    _description = "Disponibilidade do Profissional"
    _order = "dia_semana, hora_inicio"

    profissional_id = fields.Many2one(
        "gz.clinica.profissional", required=True, ondelete="cascade"
    )
    dia_semana = fields.Selection(
        [
            ("0", "Segunda-feira"),
            ("1", "Terça-feira"),
            ("2", "Quarta-feira"),
            ("3", "Quinta-feira"),
            ("4", "Sexta-feira"),
            ("5", "Sábado"),
            ("6", "Domingo"),
        ],
        string="Dia da Semana",
        required=True,
    )
    hora_inicio = fields.Float("Hora de Início", required=True)
    hora_fim = fields.Float("Hora de Fim", required=True)
    consultorio_id = fields.Many2one("gz.clinica.consultorio", string="Consultório")
