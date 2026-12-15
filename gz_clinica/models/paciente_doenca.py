# -*- coding: utf-8 -*-
from odoo import fields, models


class PacienteDoenca(models.Model):
    _name = "gz.clinica.paciente.doenca"
    _description = "Doença do Paciente"
    _order = "data_diagnostico desc"

    paciente_id = fields.Many2one(
        "res.partner", required=True, ondelete="cascade",
        domain=[("is_paciente", "=", True)],
    )
    cid_id = fields.Many2one("gz.clinica.cid10", string="CID-10", help="Diagnóstico pela classificação CID-10.")
    nome_doenca = fields.Char(
        "Doença", help="Nome livre, caso não haja CID-10 correspondente."
    )
    data_diagnostico = fields.Date("Data do Diagnóstico", help="Quando foi diagnosticada.")
    status = fields.Selection(
        [
            ("ativo", "Ativo"),
            ("controlado", "Controlado"),
            ("curado", "Curado"),
            ("cronico", "Crônico"),
        ],
        string="Status",
        default="ativo", help="Ativa, controlada, curada ou crônica.")
    is_familiar = fields.Boolean(
        "Doença Familiar", help="Marque se for histórico familiar, não do paciente."
    )
    parentesco = fields.Char(
        "Parentesco", help="Preencher se for doença familiar (ex: Pai, Mãe, Avó)."
    )
    observacoes = fields.Text("Observações", help="Detalhes da condição.")
