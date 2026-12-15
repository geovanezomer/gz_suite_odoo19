# -*- coding: utf-8 -*-
from odoo import fields, models


class Convenio(models.Model):
    _name = "gz.clinica.convenio"
    _description = "Convênio (Operadora de Saúde)"
    _order = "name"

    name = fields.Char("Nome do Convênio", required=True)
    cnpj = fields.Char("CNPJ")
    registro_ans = fields.Char("Registro ANS")
    telefone = fields.Char("Telefone")
    email = fields.Char("E-mail")
    ativo = fields.Boolean("Ativo", default=True)
    observacoes = fields.Text("Observações")

    paciente_convenio_ids = fields.One2many(
        "gz.clinica.paciente.convenio", "convenio_id", string="Pacientes Vinculados"
    )
