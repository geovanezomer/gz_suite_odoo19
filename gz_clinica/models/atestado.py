# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.addons.gz_base.rotulo import gz_rotulo
from markupsafe import Markup
from odoo.exceptions import UserError, ValidationError
from .gz_marcas import gz_marca
from .gz_rastro import registrar_na_ficha


class Atestado(models.Model):
    _name = "gz.clinica.atestado"
    _description = "Atestado Médico"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "data_emissao desc"

    @api.depends("name", "paciente_id", "data_emissao")
    def _compute_display_name(self):
        # gz_rotulo (26/09/2026): antes, campo vazio virava "False" no
        # título, e a hora saía em UTC (três horas à frente).
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["name", "paciente_id", "data_emissao"])

    name = fields.Char("Referência", default="Novo", readonly=True, copy=False, help="Número do atestado.")

    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True,
        domain=[("is_paciente", "=", True)], tracking=True, help="Paciente do atestado.")
    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional Emissor", required=True, tracking=True, help="Profissional que emite e assina.")
    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", tracking=True, help="Atendimento de origem.")

    data_emissao = fields.Date(
        "Data de Emissão", default=fields.Date.today, tracking=True, help="Data de emissão.")
    dias_afastamento = fields.Integer(
        "Dias de Afastamento", default=1, tracking=True,
        help="Número de dias de afastamento do trabalho ou atividades.",
    )
    data_inicio = fields.Date(
        "Início do Afastamento", default=fields.Date.today, tracking=True, help="Primeiro dia do afastamento.")

    tipo = fields.Selection(
        [
            ("trabalho", "Afastamento do Trabalho"),
            ("escolar", "Justificativa Escolar"),
            ("comparecimento", "Comparecimento"),
            ("apto", "Apto para Atividade"),
        ],
        string="Tipo de Atestado",
        default="trabalho",
        required=True,
        tracking=True, help="Trabalho, escolar, comparecimento ou aptidão.")
    cid_ids = fields.Many2many(
        "gz.clinica.cid10", string="CID-10",
        help="CIDs relacionados. Opcional — só incluir com autorização do paciente.",
    )
    incluir_cid = fields.Boolean(
        "Incluir CID no Atestado",
        default=False,
        tracking=True,
        help="Só marque com autorização expressa do paciente (art. 7º Res. CFM 1.658/2002).",
    )
    texto = fields.Text(
        "Texto do Atestado",
        help="Texto adicional ou personalizado. Se em branco, o sistema gera automaticamente.",
        tracking=True,
    )
    company_id = fields.Many2one(
        "res.company", string="Filial",
        default=lambda self: self.env.company,
        help="Filial emissora do atestado.",
    )

    @api.constrains("paciente_id", "consulta_id")
    def _check_paciente_da_consulta(self):
        """O documento é do paciente da consulta (I1-B2, 2010b).

        Sem a trava, o atestado ligado à consulta do paciente X saía em nome de Y, e o
        rastro ia para a ficha de Y. A consulta de OUTRO profissional continua valendo
        (substituição e plantão): só o paciente é conferido. A consulta é lida em `sudo` só para
        comparar — quem substitui não precisa enxergar a consulta do colega, e a mensagem não diz
        de quem ela é.
        """
        for rec in self.filtered("consulta_id"):
            if rec.consulta_id.sudo().paciente_id != rec.paciente_id:
                raise ValidationError(_(
                    "Este atestado está ligado a uma consulta de outro paciente. Escolha a "
                    "consulta deste paciente ou deixe o campo Consulta em branco."))

    @api.onchange("consulta_id")
    def _onchange_consulta_company(self):
        if self.consulta_id and self.consulta_id.company_id:
            self.company_id = self.consulta_id.company_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                company = self.env["res.company"].browse(
                    vals.get("company_id") or self.env.company.id
                )
                vals["name"] = company.gz_gerar_codigo_documento(
                    "gz.clinica.atestado", "ATE"
                )
        records = super().create(vals_list)
        for rec in records:
            # Rastro na ficha sem exigir "Criação de contatos" do médico (OBS-1, 2010b).
            registrar_na_ficha(rec, rec.paciente_id, Markup(
                "📄 <b>Atestado emitido</b> — {} ({}, {} dia(s))").format(
                    rec.name, dict(rec._fields["tipo"].selection).get(rec.tipo, ""),
                    rec.dias_afastamento), operacao="create")
        return records

    def write(self, vals):
        """Atestado de consulta finalizada é imutável — documento legal
        emitido não pode ter dias/CID/texto alterados retroativamente."""
        if not gz_marca(self.env, "gz_recompute_interno"):
            protegidas = self.filtered(
                lambda r: r.consulta_id and r.consulta_id.estado == "finalizada"
            )
            if protegidas:
                raise UserError(_(
                    "Este atestado pertence a uma consulta já finalizada "
                    "e não pode mais ser editado.\n\n"
                    "Se houve erro, emita um novo atestado corrigido."
                ))
        return super().write(vals)

    def unlink(self):
        """Atestado é documento médico emitido — nunca pode ser deletado."""
        raise UserError(_(
            "Não é possível deletar atestados. Uma vez emitido, o atestado "
            "médico é um documento com validade legal e precisa ser preservado.\n\n"
            "Se houve erro, emita um novo atestado corrigindo — o histórico "
            "do paciente mostrará ambos."
        ))
