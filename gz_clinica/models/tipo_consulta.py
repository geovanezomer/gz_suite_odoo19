# -*- coding: utf-8 -*-
from odoo import fields, models


class TipoConsulta(models.Model):
    _name = "gz.clinica.tipo.consulta"
    _description = "Tipo de Consulta"
    _order = "name"

    name = fields.Char("Nome", required=True, help="Nome do tipo (ex.: primeira consulta, retorno).")
    tipo = fields.Selection(
        [("medica", "Médica"), ("odontologica", "Odontológica")],
        string="Tipo",
        default="medica",
        required=True,
        help="Define se este tipo de consulta aparece no menu "
             "Consultório (médica) ou Odontologia (odontológica).",
    )
    duracao_padrao = fields.Float("Duração Padrão (min)", default=30.0, help="Tempo reservado na agenda para este tipo, em minutos.")
    valor_padrao = fields.Monetary("Valor Padrão", help="Preço de referência do tipo de consulta.")
    #: O ELO que faltava entre o atendimento e a tabela de preços.
    #:
    #: Sem ele não havia como a consulta chegar à coparticipação do
    #: convênio — e por isso o valor acabou como texto fixo no template
    #: do portal.
    #:
    #: Opcional: nem todo tipo de consulta precisa cobrar à parte, e
    #: exigir o vínculo travaria o cadastro de quem ainda não mapeou.
    procedimento_id = fields.Many2one(
        "gz.clinica.procedimento", string="Procedimento",
        ondelete="set null",
        help="Liga este tipo de consulta à tabela de coparticipação "
             "dos convênios. Em branco, não há valor a cobrar do "
             "associado além da mensalidade.")
    currency_id = fields.Many2one(
        "res.currency",
        default=lambda self: self.env.company.currency_id,
        required=True,
    )
    active = fields.Boolean("Ativo", default=True)
