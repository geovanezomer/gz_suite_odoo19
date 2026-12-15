# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models


class Paciente(models.Model):
    _name = "gz.clinica.paciente"
    _description = "Paciente"
    _inherits = {"res.partner": "partner_id"}
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name"

    partner_id = fields.Many2one(
        "res.partner",
        string="Contato",
        required=True,
        ondelete="cascade",
        help="Registro de contato correspondente (endereço, telefone, e-mail).",
    )

    # ── Informações Gerais ──
    data_nascimento = fields.Date("Data de Nascimento", tracking=True)
    idade = fields.Char("Idade", compute="_compute_idade")
    sexo = fields.Selection(
        [("M", "Masculino"), ("F", "Feminino"), ("O", "Outro")], string="Sexo"
    )
    cpf_paciente = fields.Char("CPF")
    rg = fields.Char("RG")
    tipo_sanguineo = fields.Selection(
        [
            ("A+", "A+"), ("A-", "A-"),
            ("B+", "B+"), ("B-", "B-"),
            ("AB+", "AB+"), ("AB-", "AB-"),
            ("O+", "O+"), ("O-", "O-"),
        ],
        string="Tipo Sanguíneo",
    )
    alergias = fields.Text("Alergias")
    medicacoes_uso_regular = fields.Text("Medicações de Uso Regular")
    informacoes_criticas = fields.Text(
        "Informações Críticas",
        help="Informações importantes que todo profissional deve ver antes do atendimento.",
    )
    foto_paciente = fields.Binary("Foto")
    falecido = fields.Boolean("Falecido")
    data_falecimento = fields.Date("Data de Falecimento")

    # ── Convênio ──
    convenio_ids = fields.One2many(
        "gz.clinica.paciente.convenio", "paciente_id", string="Convênios"
    )
    tem_convenio_ativo = fields.Boolean(
        "Tem Convênio Ativo", compute="_compute_tem_convenio_ativo", store=True
    )

    # ── Doenças ──
    doenca_ids = fields.One2many(
        "gz.clinica.paciente.doenca", "paciente_id", string="Doenças"
    )

    # ── Vacinas ──
    vacina_ids = fields.One2many(
        "gz.clinica.paciente.vacina", "paciente_id", string="Vacinas"
    )

    # ── Estilo de Vida (um registro por paciente) ──
    estilo_vida_ids = fields.One2many(
        "gz.clinica.estilo.vida", "paciente_id", string="Estilo de Vida"
    )

    # ── Socioeconômica (um registro por paciente) ──
    socioeconomico_ids = fields.One2many(
        "gz.clinica.socioeconomico", "paciente_id", string="Socioeconômica"
    )

    # ── Consultas / Prescrições / Exames ──
    consulta_ids = fields.One2many(
        "gz.clinica.consulta", "paciente_id", string="Consultas"
    )
    prescricao_ids = fields.One2many(
        "gz.clinica.prescricao", "paciente_id", string="Prescrições"
    )
    exame_ids = fields.One2many("gz.clinica.exame", "paciente_id", string="Exames")

    # ── Contadores (smart buttons) ──
    consulta_count = fields.Integer(compute="_compute_counts", string="Nº Consultas")
    prescricao_count = fields.Integer(
        compute="_compute_counts", string="Nº Prescrições"
    )
    exame_count = fields.Integer(compute="_compute_counts", string="Nº Exames")

    @api.depends("data_nascimento", "falecido", "data_falecimento")
    def _compute_idade(self):
        for rec in self:
            if not rec.data_nascimento:
                rec.idade = ""
                continue
            fim = rec.data_falecimento if rec.falecido and rec.data_falecimento else fields.Date.today()
            delta = relativedelta(fim, rec.data_nascimento)
            partes = []
            if delta.years:
                partes.append(f"{delta.years}a")
            if delta.months:
                partes.append(f"{delta.months}m")
            if not partes:
                partes.append(f"{delta.days}d")
            sufixo = " (falecido)" if rec.falecido else ""
            rec.idade = " ".join(partes) + sufixo

    @api.depends("convenio_ids.ativo")
    def _compute_tem_convenio_ativo(self):
        for rec in self:
            rec.tem_convenio_ativo = bool(
                rec.convenio_ids.filtered(lambda c: c.ativo)
            )

    def _compute_counts(self):
        for rec in self:
            rec.consulta_count = len(rec.consulta_ids)
            rec.prescricao_count = len(rec.prescricao_ids)
            rec.exame_count = len(rec.exame_ids)

    def action_ver_consultas(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Consultas"),
            "res_model": "gz.clinica.consulta",
            "view_mode": "list,form",
            "domain": [("paciente_id", "=", self.id)],
            "context": {"default_paciente_id": self.id},
        }

    def action_ver_prescricoes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Prescrições"),
            "res_model": "gz.clinica.prescricao",
            "view_mode": "list,form",
            "domain": [("paciente_id", "=", self.id)],
            "context": {"default_paciente_id": self.id},
        }

    def action_ver_exames(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Exames"),
            "res_model": "gz.clinica.exame",
            "view_mode": "list,form",
            "domain": [("paciente_id", "=", self.id)],
            "context": {"default_paciente_id": self.id},
        }


class EstiloVida(models.Model):
    _name = "gz.clinica.estilo.vida"
    _description = "Estilo de Vida do Paciente"

    paciente_id = fields.Many2one(
        "gz.clinica.paciente", required=True, ondelete="cascade"
    )
    fumante = fields.Selection(
        [("nunca", "Nunca fumou"), ("ex", "Ex-fumante"), ("atual", "Fumante")],
        string="Tabagismo",
    )
    cigarros_dia = fields.Integer("Cigarros por Dia")
    consome_alcool = fields.Selection(
        [
            ("nunca", "Nunca"),
            ("social", "Socialmente"),
            ("frequente", "Frequentemente"),
        ],
        string="Consumo de Álcool",
    )
    pratica_exercicio = fields.Boolean("Pratica Exercício Físico")
    frequencia_exercicio = fields.Char("Frequência do Exercício")
    tipo_dieta = fields.Selection(
        [
            ("comum", "Comum"),
            ("vegetariana", "Vegetariana"),
            ("vegana", "Vegana"),
            ("restricao", "Com Restrição Médica"),
        ],
        string="Tipo de Dieta",
    )
    horas_sono = fields.Float("Horas de Sono por Noite")
    uso_drogas = fields.Boolean("Uso de Drogas Recreativas")
    observacoes = fields.Text("Observações")


class Socioeconomico(models.Model):
    _name = "gz.clinica.socioeconomico"
    _description = "Avaliação Socioeconômica do Paciente"

    paciente_id = fields.Many2one(
        "gz.clinica.paciente", required=True, ondelete="cascade"
    )
    escolaridade = fields.Selection(
        [
            ("fundamental_inc", "Ensino Fundamental Incompleto"),
            ("fundamental", "Ensino Fundamental Completo"),
            ("medio_inc", "Ensino Médio Incompleto"),
            ("medio", "Ensino Médio Completo"),
            ("superior_inc", "Ensino Superior Incompleto"),
            ("superior", "Ensino Superior Completo"),
            ("pos", "Pós-graduação"),
        ],
        string="Escolaridade",
    )
    ocupacao = fields.Char("Ocupação/Profissão")
    renda_familiar = fields.Selection(
        [
            ("ate_1sm", "Até 1 salário mínimo"),
            ("1_3sm", "De 1 a 3 salários mínimos"),
            ("3_5sm", "De 3 a 5 salários mínimos"),
            ("5_10sm", "De 5 a 10 salários mínimos"),
            ("mais_10sm", "Mais de 10 salários mínimos"),
        ],
        string="Renda Familiar",
    )
    tipo_moradia = fields.Selection(
        [
            ("propria", "Própria"),
            ("alugada", "Alugada"),
            ("cedida", "Cedida"),
            ("financiada", "Financiada"),
        ],
        string="Tipo de Moradia",
    )
    condicoes_saneamento = fields.Selection(
        [
            ("adequado", "Adequado (água tratada, esgoto)"),
            ("parcial", "Parcial"),
            ("precario", "Precário"),
        ],
        string="Condições de Saneamento",
    )
    pessoas_residencia = fields.Integer("Pessoas na Residência")
    observacoes = fields.Text("Observações")
