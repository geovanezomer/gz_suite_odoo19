# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class Consulta(models.Model):
    _name = "gz.clinica.consulta"
    _description = "Consulta"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "data_hora desc"

    name = fields.Char(
        "Referência", default="Novo", readonly=True, copy=False
    )

    paciente_id = fields.Many2one(
        "gz.clinica.paciente", string="Paciente", required=True, tracking=True
    )
    profissional_id = fields.Many2one(
        "gz.clinica.profissional", string="Profissional", required=True, tracking=True
    )
    tipo_profissional = fields.Selection(
        related="profissional_id.tipo", string="Tipo de Profissional", store=True
    )
    consultorio_id = fields.Many2one("gz.clinica.consultorio", string="Consultório")
    convenio_id = fields.Many2one(
        "gz.clinica.convenio",
        string="Convênio",
        help="Deixe vazio se for atendimento particular.",
    )
    tipo_consulta_id = fields.Many2one(
        "gz.clinica.tipo.consulta", string="Tipo de Consulta"
    )

    data_hora = fields.Datetime(
        "Data e Hora Agendada", default=fields.Datetime.now, required=True
    )
    tipo_visita = fields.Selection(
        [
            ("consulta", "Consulta"),
            ("retorno", "Retorno"),
            ("urgencia", "Urgência"),
        ],
        string="Tipo de Visita",
        default="consulta",
        required=True,
    )

    estado = fields.Selection(
        [
            ("agendada", "Agendada"),
            ("aguardando_triagem", "Aguardando Triagem"),
            ("em_triagem", "Em Triagem"),
            ("aguardando_medico", "Aguardando Médico"),
            ("em_atendimento", "Em Atendimento"),
            ("finalizada", "Finalizada"),
            ("cancelada", "Cancelada"),
            ("falta", "Falta"),
        ],
        string="Status",
        default="agendada",
        tracking=True,
        copy=False,
    )

    hora_checkin = fields.Datetime("Check-in", readonly=True, copy=False)
    hora_chamada = fields.Datetime("Hora da Chamada", readonly=True, copy=False)
    hora_finalizacao = fields.Datetime("Hora de Finalização", readonly=True, copy=False)

    # ── Triagem (related, somente leitura aqui — preenchido no modelo triagem) ──
    triagem_id = fields.One2many(
        "gz.clinica.triagem", "consulta_id", string="Triagem"
    )
    tem_triagem = fields.Boolean(compute="_compute_tem_triagem")

    # ── SOAP (preenchido pelo profissional) ──
    queixa_principal = fields.Text("Queixa Principal")
    soap_s = fields.Text("Subjetivo (S)", help="Sintomas relatados pelo paciente.")
    soap_o = fields.Text("Objetivo (O)", help="Exame físico, achados observados.")
    soap_a = fields.Text("Avaliação (A)", help="Diagnóstico, hipóteses diagnósticas.")
    soap_p = fields.Text("Plano (P)", help="Conduta, tratamento, orientações, retorno.")

    # ── Diagnóstico ──
    cid_ids = fields.Many2many("gz.clinica.cid10", string="CID-10")

    # ── Relacionamentos ──
    prescricao_ids = fields.One2many(
        "gz.clinica.prescricao", "consulta_id", string="Prescrições"
    )
    exame_ids = fields.One2many("gz.clinica.exame", "consulta_id", string="Exames")
    prescricao_count = fields.Integer(compute="_compute_prescricao_count")
    exame_count = fields.Integer(compute="_compute_exame_count")

    # ── Faturamento ──
    fatura_id = fields.Many2one("account.move", string="Fatura", copy=False)
    isento_fatura = fields.Boolean("Isento de Fatura")

    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company
    )

    @api.depends("triagem_id")
    def _compute_tem_triagem(self):
        for rec in self:
            rec.tem_triagem = bool(rec.triagem_id)

    def _compute_prescricao_count(self):
        for rec in self:
            rec.prescricao_count = len(rec.prescricao_ids)

    def _compute_exame_count(self):
        for rec in self:
            rec.exame_count = len(rec.exame_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "gz.clinica.consulta"
                ) or "Novo"
        return super().create(vals_list)

    # ------------------------------------------------------------------
    # Transições de estado
    # ------------------------------------------------------------------

    def action_fazer_checkin(self):
        for rec in self:
            if rec.estado != "agendada":
                raise UserError(
                    _("Só é possível fazer check-in de consultas agendadas.")
                )
            rec.write(
                {
                    "estado": "aguardando_triagem",
                    "hora_checkin": fields.Datetime.now(),
                }
            )

    def action_iniciar_triagem(self):
        for rec in self:
            if rec.estado != "aguardando_triagem":
                raise UserError(
                    _("Só é possível iniciar triagem após o check-in.")
                )
            rec.estado = "em_triagem"

    def action_iniciar_triagem_e_abrir(self):
        """Usado no botão da lista 'Aguardando Triagem': cria o
        registro de triagem (se ainda não existir) e abre o
        formulário pra enfermagem preencher."""
        self.ensure_one()
        if self.estado == "aguardando_triagem":
            self.action_iniciar_triagem()
        triagem = self.triagem_id
        if not triagem:
            triagem = self.env["gz.clinica.triagem"].create(
                {"consulta_id": self.id}
            )
        return {
            "type": "ir.actions.act_window",
            "name": _("Triagem"),
            "res_model": "gz.clinica.triagem",
            "view_mode": "form",
            "res_id": triagem.id,
            "target": "current",
        }

    def action_concluir_triagem(self):
        """Chamado pelo modelo de Triagem quando o registro é concluído."""
        for rec in self:
            rec.estado = "aguardando_medico"
            self.env["gz.clinica.fila"].sudo().create(
                {"consulta_id": rec.id}
            )

    def action_chamar_paciente(self):
        for rec in self:
            if rec.estado != "aguardando_medico":
                raise UserError(
                    _("Só é possível chamar pacientes que já passaram pela triagem.")
                )
            rec.write(
                {"estado": "em_atendimento", "hora_chamada": fields.Datetime.now()}
            )
            fila = self.env["gz.clinica.fila"].search(
                [("consulta_id", "=", rec.id)], limit=1
            )
            if fila:
                fila.estado = "em_atendimento"

    def action_finalizar_atendimento(self):
        for rec in self:
            if rec.estado != "em_atendimento":
                raise UserError(
                    _("Só é possível finalizar consultas em atendimento.")
                )
            rec.write(
                {"estado": "finalizada", "hora_finalizacao": fields.Datetime.now()}
            )
            fila = self.env["gz.clinica.fila"].search(
                [("consulta_id", "=", rec.id)], limit=1
            )
            if fila:
                fila.estado = "atendido"

    def action_cancelar(self):
        for rec in self:
            rec.estado = "cancelada"

    def action_marcar_falta(self):
        for rec in self:
            rec.estado = "falta"

    def action_reabrir(self):
        for rec in self:
            rec.estado = "agendada"

    def action_ver_prescricoes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Prescrições"),
            "res_model": "gz.clinica.prescricao",
            "view_mode": "list,form",
            "domain": [("consulta_id", "=", self.id)],
            "context": {
                "default_consulta_id": self.id,
                "default_paciente_id": self.paciente_id.id,
            },
        }

    def action_ver_exames(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Exames"),
            "res_model": "gz.clinica.exame",
            "view_mode": "list,form",
            "domain": [("consulta_id", "=", self.id)],
            "context": {
                "default_consulta_id": self.id,
                "default_paciente_id": self.paciente_id.id,
            },
        }
