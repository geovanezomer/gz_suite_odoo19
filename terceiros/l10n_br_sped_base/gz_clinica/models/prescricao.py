# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class Prescricao(models.Model):
    _name = "gz.clinica.prescricao"
    _description = "Prescrição Médica"
    _order = "data desc"

    name = fields.Char("Referência", default="Novo", readonly=True, copy=False)

    paciente_id = fields.Many2one(
        "gz.clinica.paciente", string="Paciente", required=True
    )
    profissional_id = fields.Many2one(
        "gz.clinica.profissional", string="Profissional", required=True
    )
    consulta_id = fields.Many2one("gz.clinica.consulta", string="Consulta")
    data = fields.Datetime("Data", default=fields.Datetime.now)

    item_ids = fields.One2many(
        "gz.clinica.prescricao.item", "prescricao_id", string="Itens"
    )
    observacoes = fields.Text("Observações Gerais")

    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "gz.clinica.prescricao"
                ) or "Novo"
        return super().create(vals_list)

    def action_imprimir(self):
        self.ensure_one()
        return self.env.ref(
            "gz_clinica.action_report_receita_medica"
        ).report_action(self)


class PrescricaoItem(models.Model):
    _name = "gz.clinica.prescricao.item"
    _description = "Item da Prescrição"
    _order = "sequence, id"

    prescricao_id = fields.Many2one(
        "gz.clinica.prescricao", required=True, ondelete="cascade"
    )
    sequence = fields.Integer("Sequência", default=10)
    medicamento = fields.Char("Medicamento", required=True)
    dosagem = fields.Char("Dosagem", help="Ex: 500mg, 1 comprimido")
    via_administracao = fields.Selection(
        [
            ("oral", "Oral"),
            ("topica", "Tópica"),
            ("intramuscular", "Intramuscular"),
            ("intravenosa", "Intravenosa"),
            ("subcutanea", "Subcutânea"),
            ("outra", "Outra"),
        ],
        string="Via",
        default="oral",
    )
    posologia = fields.Char(
        "Posologia", help="Ex: 1 comprimido a cada 8 horas por 7 dias"
    )
    duracao_dias = fields.Integer("Duração (dias)")
    observacoes = fields.Char("Observações")
