# -*- coding: utf-8 -*-
"""Conteúdo clínico da consulta: odontograma, plano de tratamento,
prescrições e exames.

Separado pela mesma razão do ``consulta_fluxo``: são campos e ações que
tratam do **que foi feito** no atendimento, não da consulta em si nem do
seu andamento.

Mesmo modelo, via ``_inherit``.
"""
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class ConsultaClinico(models.Model):
    _inherit = "gz.clinica.consulta"

    # Campos junto dos métodos que os usam: separá-los deixaria o
    # leitor procurando o compute em outro arquivo.
    # ── Odontograma (só para consultas odontológicas) ──
    odontograma_ids = fields.One2many(
        "gz.clinica.odontograma", "consulta_id", string="Odontograma", help="Odontogramas registrados neste atendimento.")
    # Rótulo distinto do odontograma_ids acima: são coisas diferentes —
    # a coleção da consulta e o atalho para o registro atual. Rótulos
    # iguais confundiam em filtros e exportações, e o registry acusava.
    odontograma_id = fields.Many2one(
        "gz.clinica.odontograma", string="Odontograma atual",
        compute="_compute_odontograma_id",
        help="Odontograma desta consulta (criado sob demanda).",
    )

    # ── Planos de tratamento ──
    plano_tratamento_ids = fields.One2many(
        "gz.clinica.plano.tratamento", "consulta_id",
        string="Planos de Tratamento", help="Planos de tratamento criados neste atendimento.")
    plano_tratamento_count = fields.Integer(
        compute="_compute_plano_tratamento_count", help="Quantidade de planos de tratamento.")

    prescricao_count = fields.Integer(compute="_compute_prescricao_count", help="Quantidade de prescrições.")
    exame_count = fields.Integer(compute="_compute_exame_count", help="Quantidade de exames solicitados.")

    @api.depends("odontograma_ids")
    def _compute_odontograma_id(self):
        for rec in self:
            rec.odontograma_id = rec.odontograma_ids[:1]

    def action_abrir_odontograma(self):
        """Abre o odontograma da consulta — cria automaticamente na
        primeira vez, já com os 32 dentes prontos pra marcar."""
        self.ensure_one()
        odonto = self.odontograma_ids[:1]
        if not odonto:
            odonto = self.env["gz.clinica.odontograma"].create({
                "consulta_id": self.id,
                "denticao": "permanente",
            })
            odonto.action_gerar_dentes()
        return {
            "type": "ir.actions.act_window",
            "name": _("Odontograma"),
            "res_model": "gz.clinica.odontograma",
            "res_id": odonto.id,
            "view_mode": "form",
            "target": "current",
        }

    @api.depends("plano_tratamento_ids")
    def _compute_plano_tratamento_count(self):
        for rec in self:
            rec.plano_tratamento_count = len(rec.plano_tratamento_ids)

    def action_criar_plano_tratamento(self):
        """Cria um plano de tratamento já vinculado a esta consulta,
        paciente, profissional e (se houver) odontograma."""
        self.ensure_one()
        plano = self.env["gz.clinica.plano.tratamento"].create({
            "paciente_id": self.paciente_id.id,
            "consulta_id": self.id,
            "profissional_id": self.profissional_id.id,
            "odontograma_id": self.odontograma_id.id if self.odontograma_id else False,
            "company_id": self.company_id.id,
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Plano de Tratamento"),
            "res_model": "gz.clinica.plano.tratamento",
            "res_id": plano.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_ver_planos_tratamento(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Planos de Tratamento"),
            "res_model": "gz.clinica.plano.tratamento",
            "view_mode": "list,form",
            "domain": [("consulta_id", "=", self.id)],
            "context": {
                "default_consulta_id": self.id,
                "default_paciente_id": self.paciente_id.id,
                "default_profissional_id": self.profissional_id.id,
            },
        }

    def _compute_prescricao_count(self):
        for rec in self:
            rec.prescricao_count = len(rec.prescricao_ids)

    def _compute_exame_count(self):
        for rec in self:
            rec.exame_count = len(rec.exame_ids)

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
