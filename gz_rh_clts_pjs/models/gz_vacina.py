# -*- coding: utf-8 -*-
"""Vacinação — NR-32 obriga para trabalhador da saúde.

O QUE A NR-32 EXIGE
====================
Hepatite B é obrigatória para todo trabalhador da saúde (NR-32.2.4.17).
Tétano e difteria são exigidos pela NR-7 quando há risco biológico.
Gripe (influenza) é recomendada anualmente pela ANVISA.

A fiscalização pede o comprovante; sem ele é notificação e, na
reincidência, multa.

Numa clínica de saúde a ironia é a mesma do ASO: o serviço existe em
casa, mas o registro é obrigação.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class GzRhVacina(models.Model):
    _name = "gz.rh.vacina"
    _description = "Vacinação do trabalhador"
    _order = "data desc, employee_id"
    _inherit = ["mail.thread"]
    _rec_name = "display_name"

    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário", required=True,
        tracking=True, index=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="employee_id.company_id", store=True, index=True)

    tipo = fields.Selection(
        [("hepatite_b", "Hepatite B"),
         ("tetano", "Tétano e Difteria (dT)"),
         ("gripe", "Influenza (gripe)"),
         ("covid", "COVID-19"),
         ("outra", "Outra")],
        string="Vacina", required=True, tracking=True)
    tipo_outro = fields.Char(
        string="Qual vacina",
        help="Preencha quando o tipo for 'Outra'.")

    dose = fields.Selection(
        [("1", "1ª dose"), ("2", "2ª dose"), ("3", "3ª dose"),
         ("reforco", "Reforço"), ("unica", "Dose única"),
         ("anual", "Anual")],
        string="Dose", required=True, tracking=True)

    data = fields.Date(
        string="Data da aplicação", required=True, tracking=True,
        default=lambda s: fields.Date.today())
    validade = fields.Date(
        string="Válido até", tracking=True,
        help="Hepatite B: sem validade após esquema completo (3 doses). "
             "Tétano: 10 anos. Gripe: 12 meses.")
    lote = fields.Char(string="Lote da vacina")
    local = fields.Char(
        string="Local de aplicação",
        help="UBS, clínica, farmácia, campanha.")

    anexo_ids = fields.Many2many(
        "ir.attachment", string="Comprovante",
        help="Caderneta ou certificado escaneado.")

    # Controle de vencimento — mesma lógica do ASO.
    dias_para_vencer = fields.Integer(
        compute="_compute_vencimento", store=True)
    situacao = fields.Selection(
        [("vigente", "Vigente"),
         ("atencao", "Vence em 30 dias"),
         ("vencida", "Vencida"),
         ("sem_validade", "Sem validade")],
        compute="_compute_vencimento", store=True, string="Situação")

    display_name = fields.Char(compute="_compute_display_name")

    # ------------------------------------------------------------------
    @api.depends("validade")
    def _compute_vencimento(self):
        hoje = fields.Date.context_today(self)
        for v in self:
            if not v.validade:
                v.dias_para_vencer = 0
                v.situacao = "sem_validade"
                continue
            delta = (v.validade - hoje).days
            v.dias_para_vencer = delta
            if delta < 0:
                v.situacao = "vencida"
            elif delta <= 30:
                v.situacao = "atencao"
            else:
                v.situacao = "vigente"

    @api.depends("employee_id", "tipo", "dose")
    def _compute_display_name(self):
        rotulos = dict(self._fields["tipo"].selection)
        for v in self:
            v.display_name = "%s · %s · %s" % (
                v.employee_id.name or "?",
                rotulos.get(v.tipo, v.tipo_outro or "?"),
                dict(self._fields["dose"].selection).get(v.dose, "?"))

    @api.constrains("tipo", "tipo_outro")
    def _check_tipo_outro(self):
        for v in self:
            if v.tipo == "outra" and not v.tipo_outro:
                raise ValidationError(_(
                    "Informe o nome da vacina quando o tipo for 'Outra'."))

    @api.onchange("tipo")
    def _onchange_validade_sugerida(self):
        """Sugere validade padrão por tipo."""
        for v in self:
            if not v.data:
                continue
            if v.tipo == "tetano":
                v.validade = v.data + timedelta(days=3650)  # 10 anos
            elif v.tipo == "gripe":
                v.validade = v.data + timedelta(days=365)
            elif v.tipo == "hepatite_b" and v.dose == "3":
                # Esquema completo: sem validade.
                v.validade = False
