# -*- coding: utf-8 -*-
from odoo import fields, models


class PacienteDoenca(models.Model):
    _name = "gz.clinica.paciente.doenca"
    _description = "Doença do Paciente"
    _order = "data_diagnostico desc"

    paciente_id = fields.Many2one(
        "gz.clinica.paciente", required=True, ondelete="cascade"
    )
    cid_id = fields.Many2one("gz.clinica.cid10", string="CID-10")
    nome_doenca = fields.Char(
        "Doença", help="Nome livre, caso não haja CID-10 correspondente."
    )
    data_diagnostico = fields.Date("Data do Diagnóstico")
    status = fields.Selection(
        [
            ("ativo", "Ativo"),
            ("controlado", "Controlado"),
            ("curado", "Curado"),
            ("cronico", "Crônico"),
        ],
        string="Status",
        default="ativo",
    )
    is_familiar = fields.Boolean(
        "Doença Familiar", help="Marque se for histórico familiar, não do paciente."
    )
    parentesco = fields.Char(
        "Parentesco", help="Preencher se for doença familiar (ex: Pai, Mãe, Avó)."
    )
    observacoes = fields.Text("Observações")
