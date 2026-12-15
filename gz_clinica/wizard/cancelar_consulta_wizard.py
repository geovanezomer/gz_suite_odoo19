# -*- coding: utf-8 -*-
"""Assistente de cancelamento da consulta.

Tela fina sobre `gz.clinica.consulta.gz_cancelar` (upgrade clínico,
12/10/2026). Antes o assistente gravava o estado direto no registro —
furava a máquina de estados e cancelava até quem estava no consultório — e
montava o histórico com `Markup(f"…")`, publicando como HTML o que o
usuário digitava. Agora ele só coleta motivo, quem, canal e detalhe; a
regra, os campos e o histórico são do modelo.

Contrato mantido (outros módulos criam o assistente): `consulta_id`,
`motivo`, `observacao` e `action_confirmar`. Os quatro códigos antigos de
`motivo` continuam na lista.
"""
from odoo import api, fields, models

from odoo.addons.gz_clinica.models.consulta_fluxo import CANAIS_DO_PACIENTE
from odoo.addons.gz_clinica.models.gz_selecoes import (
    CANAIS, MOTIVOS_CANCELAMENTO, QUEM_CANCELOU, QUEM_POR_MOTIVO,
)


class CancelarConsultaWizard(models.TransientModel):
    _name = "gz.clinica.cancelar.consulta.wizard"
    _description = "Cancelamento de Consulta (com motivo)"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", required=True, readonly=True,
        help="Consulta que será cancelada.",
    )
    paciente_nome = fields.Char(
        related="consulta_id.paciente_id.name", string="Paciente",
    )
    motivo = fields.Selection(
        MOTIVOS_CANCELAMENTO,
        string="Motivo do Cancelamento",
        required=True,
        help="Gravado na consulta — é o que o relatório de faltas e "
             "cancelamentos agrupa (ex.: excesso de \"Clínica reorganizou "
             "a agenda\" indica problema de escala).",
    )
    quem = fields.Selection(
        QUEM_CANCELOU, string="Quem cancelou",
        compute="_compute_quem", store=True, readonly=False,
        help="Preenchido pelo motivo. Só se escolhe no \"Outro\": "
             "paciente, clínica ou profissional.",
    )
    canal = fields.Selection(
        CANAIS, string="Por onde chegou",
        default=lambda self: self.env[
            "gz.clinica.consulta"]._gz_canal_cancelamento(),
        help="Por onde o cancelamento chegou: balcão, telefone, WhatsApp…",
    )
    observacao = fields.Char(
        "Detalhe",
        help="Detalhe do cancelamento, além do motivo. Obrigatório no "
             "\"Outro\".")

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        consulta_id = self.env.context.get("active_id")
        if consulta_id:
            vals["consulta_id"] = consulta_id
        return vals

    @api.depends("motivo", "canal")
    def _compute_quem(self):
        for wiz in self:
            wiz.quem = QUEM_POR_MOTIVO.get(wiz.motivo) or (
                "paciente" if wiz.canal in CANAIS_DO_PACIENTE else "clinica")

    def action_confirmar(self):
        self.ensure_one()
        # "quem" só vale no "Outro": nos demais motivos ele é do motivo, e
        # o modelo recusa a combinação incoerente.
        self.consulta_id.gz_cancelar(
            self.motivo, observacao=self.observacao,
            canal=self.canal or False,
            quem=self.quem if self.motivo == "outro" else None)
        return {"type": "ir.actions.act_window_close"}
