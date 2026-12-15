# -*- coding: utf-8 -*-
from odoo import api, fields, models


class Exame(models.Model):
    _name = "gz.clinica.exame"
    _description = "Exame"
    _order = "data_solicitacao desc"

    name = fields.Char("Referência", default="Novo", readonly=True, copy=False)

    paciente_id = fields.Many2one(
        "gz.clinica.paciente", string="Paciente", required=True
    )
    profissional_id = fields.Many2one(
        "gz.clinica.profissional", string="Profissional Solicitante"
    )
    consulta_id = fields.Many2one("gz.clinica.consulta", string="Consulta")

    tipo_exame = fields.Char("Tipo de Exame", required=True)
    categoria = fields.Selection(
        [
            ("laboratorial", "Laboratorial"),
            ("imagem", "Imagem"),
            ("outro", "Outro"),
        ],
        string="Categoria",
        default="laboratorial",
    )
    data_solicitacao = fields.Datetime("Data da Solicitação", default=fields.Datetime.now)
    data_resultado = fields.Datetime("Data do Resultado")

    estado = fields.Selection(
        [
            ("solicitado", "Solicitado"),
            ("agendado", "Agendado"),
            ("realizado", "Realizado"),
            ("resultado_disponivel", "Resultado Disponível"),
            ("cancelado", "Cancelado"),
        ],
        string="Status",
        default="solicitado",
    )

    resultado_texto = fields.Text("Resultado (texto)")
    resultado_arquivo = fields.Binary("Anexo do Resultado")
    resultado_arquivo_nome = fields.Char("Nome do Arquivo")

    observacoes = fields.Text("Observações")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "gz.clinica.exame"
                ) or "Novo"
        return super().create(vals_list)
