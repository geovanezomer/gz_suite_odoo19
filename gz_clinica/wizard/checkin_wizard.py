# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class CheckinWizard(models.TransientModel):
    _name = "gz.clinica.checkin.wizard"
    _description = "Assistente de Check-in"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", required=True, help="Consulta em que o paciente está chegando.")
    gz_bloqueia_sem_beneficio = fields.Boolean(
        related="consulta_id.company_id.gz_checkin_bloqueia_sem_beneficio",
        help="A filial recusa check-in de quem está sem benefício. Define se "
             "o aviso é bloqueio (vermelho) ou atenção (amarelo).")
    paciente_id = fields.Many2one("res.partner", string="Paciente", readonly=True, help="Paciente que chegou.")
    data_hora_agendada = fields.Datetime("Horário Agendado", readonly=True, help="Horário marcado — compare com a hora de chegada.")
    #: Espelhos do semáforo, para o wizard mostrar antes de confirmar.
    #: `related` porque o julgamento é da consulta — duas avaliações
    #: divergiriam, e a divergência apareceria como a lista dizendo
    #: verde e o wizard vermelho.
    gz_beneficio_situacao = fields.Selection(
        related="consulta_id.gz_beneficio_situacao", readonly=True)
    gz_beneficio_motivo = fields.Char(
        related="consulta_id.gz_beneficio_motivo", readonly=True)

    observacao_checkin = fields.Char(
        "Observação",
        help="Informação adicional de chegada (opcional).",
    )

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        consulta_id = self.env.context.get("default_consulta_id")
        if consulta_id:
            consulta = self.env["gz.clinica.consulta"].browse(consulta_id)
            if consulta.exists():
                vals["consulta_id"] = consulta.id
                vals["paciente_id"] = consulta.paciente_id.id
                vals["data_hora_agendada"] = consulta.data_hora
        return vals

    def action_confirmar_checkin(self):
        self.ensure_one()
        self.consulta_id.action_fazer_checkin(
            observacao=self.observacao_checkin,
        )
        return {"type": "ir.actions.act_window_close"}
