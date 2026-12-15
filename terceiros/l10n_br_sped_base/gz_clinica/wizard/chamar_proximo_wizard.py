# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ChamarProximoWizard(models.TransientModel):
    _name = "gz.clinica.chamar.proximo.wizard"
    _description = "Chamar Próximo Paciente"

    profissional_id = fields.Many2one(
        "gz.clinica.profissional",
        string="Profissional",
        required=True,
        default=lambda self: self._default_profissional(),
    )
    proximo_paciente_id = fields.Many2one(
        "gz.clinica.paciente",
        string="Próximo da Fila",
        compute="_compute_proximo",
    )
    qtd_aguardando = fields.Integer(
        string="Pacientes Aguardando", compute="_compute_proximo"
    )

    @api.model
    def _default_profissional(self):
        prof = self.env["gz.clinica.profissional"].search(
            [("user_id", "=", self.env.uid)], limit=1
        )
        return prof.id if prof else False

    @api.depends("profissional_id")
    def _compute_proximo(self):
        for rec in self:
            if not rec.profissional_id:
                rec.proximo_paciente_id = False
                rec.qtd_aguardando = 0
                continue
            fila = self.env["gz.clinica.fila"].search(
                [
                    ("profissional_id", "=", rec.profissional_id.id),
                    ("estado", "=", "aguardando"),
                ],
                order="hora_entrada_fila asc",
            )
            rec.proximo_paciente_id = fila[:1].paciente_id.id if fila else False
            rec.qtd_aguardando = len(fila)

    def action_chamar_proximo(self):
        self.ensure_one()
        fila = self.env["gz.clinica.fila"].search(
            [
                ("profissional_id", "=", self.profissional_id.id),
                ("estado", "=", "aguardando"),
            ],
            order="hora_entrada_fila asc",
            limit=1,
        )
        if not fila:
            raise UserError(_("Não há pacientes aguardando para este profissional."))
        fila.action_chamar()
        return {
            "type": "ir.actions.act_window",
            "name": _("Atendimento"),
            "res_model": "gz.clinica.consulta",
            "view_mode": "form",
            "res_id": fila.consulta_id.id,
        }
