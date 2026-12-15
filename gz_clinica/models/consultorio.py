# -*- coding: utf-8 -*-
from odoo import fields, models


class Consultorio(models.Model):
    _name = "gz.clinica.consultorio"
    _description = "Consultório / Sala de Atendimento"
    _order = "name"

    name = fields.Char("Nome/Número", required=True, help="Como a sala aparece na agenda e no painel da TV.")
    tipo = fields.Selection(
        [
            ("medico", "Médico"),
            ("odontologico", "Odontológico"),
            ("triagem", "Triagem"),
            ("outro", "Outro"),
        ],
        string="Tipo",
        default="medico",
        required=True, help="Uso principal da sala: médica, odontológica, triagem ou outro.")
    andar = fields.Char("Andar/Localização", help="Localização da sala na unidade.")

    permite_simultaneo = fields.Boolean(
        string="Comporta mais de um paciente",
        help="Sala de curativo, coleta ou vacina costuma atender vários "
             "ao mesmo tempo. Ligado, o sistema deixa de avisar sobre "
             "sobreposição de horário nesta sala.\n\n"
             "Deixe DESLIGADO em consultório comum: é lá que a "
             "sobreposição vira paciente esperando no corredor.")
    duracao_limpeza_minutos = fields.Integer(
        string="Intervalo entre atendimentos (min)", default=0,
        help="Tempo técnico de higienização e preparo. Considerado na "
             "verificação de conflito: sem ele, duas consultas coladas "
             "parecem viáveis e a segunda começa atrasada — e o atraso "
             "acumula pelo resto do dia.")
    active = fields.Boolean("Ativo", default=True)
    company_id = fields.Many2one(
        "res.company",
        string="Filial",
        required=True,
        default=lambda self: self.env.company,
        help="Filial onde este consultório está localizado.",
    )

    profissional_ids = fields.One2many(
        "hr.employee", "consultorio_id", string="Profissionais", help="Profissionais que usam esta sala como padrão.")

    def _get_import_templates(self):
        return [{
            "label": "Baixar modelo para Consultórios",
            "template": "/gz_clinica/static/src/import_templates/modelo_import_consultorios.xlsx",
        }]
