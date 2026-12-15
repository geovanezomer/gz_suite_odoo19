# -*- coding: utf-8 -*-
from odoo import fields, models


class PacienteConvenio(models.Model):
    _name = "gz.clinica.paciente.convenio"
    _description = "Convênio do Paciente"
    _order = "ativo desc, id desc"

    paciente_id = fields.Many2one(
        "gz.clinica.paciente", required=True, ondelete="cascade"
    )
    convenio_id = fields.Many2one(
        "gz.clinica.convenio", string="Convênio", required=True
    )
    numero_carteira = fields.Char("Número da Carteirinha", required=True)
    tipo_titularidade = fields.Selection(
        [("titular", "Titular"), ("dependente", "Dependente")],
        string="Titularidade",
        default="titular",
    )
    nome_titular = fields.Char(
        "Nome do Titular", help="Preencher apenas se for dependente."
    )
    data_validade = fields.Date("Validade da Carteirinha")
    ativo = fields.Boolean("Ativo", default=True)
    observacoes = fields.Text("Observações")
