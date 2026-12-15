# -*- coding: utf-8 -*-
from odoo import fields, models


class Especialidade(models.Model):
    _name = "gz.clinica.especialidade"
    _description = "Especialidade Médica/Odontológica"
    _order = "name"

    name = fields.Char("Especialidade", required=True, help="Nome exibido ao paciente e na lista de espera.")
    tipo = fields.Selection(
        [("medica", "Médica"), ("odontologica", "Odontológica")],
        string="Tipo",
        default="medica",
        required=True, help="Médica ou odontológica.")
    codigo = fields.Char("Código", help="Código do conselho (ex: CBO, CFM)")
    active = fields.Boolean("Ativo", default=True)

    filial_ids = fields.Many2many(
        "res.company",
        string="Filiais Disponíveis",
        help="Filiais (unidades) da clínica que oferecem esta especialidade. "
             "Deixe vazio se estiver disponível em todas as filiais.",
    )

    _name_uniq = models.Constraint(
        "unique(name, tipo)",
        "Já existe uma especialidade com este nome para este tipo.",
    )

    def _get_import_templates(self):
        return [{
            "label": "Baixar modelo para Especialidades",
            "template": "/gz_clinica/static/src/import_templates/modelo_import_especialidades.xlsx",
        }]
