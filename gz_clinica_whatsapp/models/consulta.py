# -*- coding: utf-8 -*-
# Copyright (C) 2025 GZ Consultoria de Negócios & Investimentos
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Extensão do modelo de consulta para integrar com o motor de regras
# de WhatsApp. Adiciona:
#   - hooks no create/write para enqueue síncrono (regras de evento)
#   - cancelamento em cascata de mensagens queued quando a consulta
#     muda de data, é cancelada ou marcada como falta
#   - o toggle "Aceita lembretes por WhatsApp?" na ficha da consulta
#   - contagem de mensagens para a view
#
# A confirmação que vivia aqui (`wl_confirmacao`) saiu no upgrade clínico
# (T6): o selo é um só, `gz_confirmada`, do gz_clinica, gravado por
# `gz_marcar_confirmacao`. A migração 19.0.1.20.0/post-10 leva os valores.

import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class Consulta(models.Model):
    _inherit = "gz.clinica.consulta"

    # ── Campos adicionais ────────────────────────────────────────────
    wl_message_ids = fields.One2many(
        "gz.clinica.whatsapp.message",
        "consulta_id",
        string="Mensagens WhatsApp",
    )
    wl_message_count = fields.Integer(
        "Msgs WhatsApp",
        compute="_compute_wl_message_count",
    )
    # ── Consentimento captado na ficha da consulta (A4) ──────────────
    # O opt-in nascia desligado e nenhum caminho do dia a dia o ligava: a
    # régua, que exige opt-in, pulava todo mundo e nenhum lembrete saía.
    # A recepção está com o paciente na frente (ou no telefone) quando
    # abre a consulta — é ali que se pergunta.
    gz_wa_opt_in_paciente = fields.Boolean(
        string="Aceita lembretes por WhatsApp?",
        compute="_compute_gz_wa_opt_in_paciente",
        inverse="_inverse_gz_wa_opt_in_paciente",
        help="Pergunte ao paciente e marque se ele aceita receber "
             "lembretes e confirmações da consulta por WhatsApp. Grava o "
             "consentimento no cadastro dele, com a data e a origem "
             "\"Ficha da consulta\".")
    gz_wa_opt_in_registrado = fields.Boolean(
        related="paciente_id.gz_wa_opt_in", string="Paciente já aceita lembretes",
        help="O cadastro do paciente já tem o consentimento para lembretes "
             "por WhatsApp. Com ele marcado, a pergunta some da ficha.")

    @api.depends("wl_message_ids")
    def _compute_wl_message_count(self):
        for rec in self:
            rec.wl_message_count = len(rec.wl_message_ids)

    @api.depends("paciente_id.gz_wa_opt_in")
    def _compute_gz_wa_opt_in_paciente(self):
        for rec in self:
            rec.gz_wa_opt_in_paciente = rec.paciente_id.gz_wa_opt_in

    def _inverse_gz_wa_opt_in_paciente(self):
        origem = self.env._("Ficha da consulta")
        for rec in self:
            if not rec.paciente_id:
                continue
            if rec.paciente_id.gz_wa_opt_in == rec.gz_wa_opt_in_paciente:
                continue
            # A origem vai pelo contexto: o carimbo de data e origem é do
            # `res.partner.write` — vale para todo caminho que marca o
            # consentimento, não só este.
            rec.paciente_id.with_context(gz_wa_opt_in_source=origem).write(
                {"gz_wa_opt_in": rec.gz_wa_opt_in_paciente})

    # ── Hook: create ─────────────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)

        # Enqueue regras de evento para estado "agendada" (criação)
        Rule = self.env["gz.clinica.whatsapp.rule"].sudo()
        rules_agendada = Rule.search([
            ("active", "=", True),
            ("trigger_mode", "=", "evento"),
            ("trigger_estado", "=", "agendada"),
        ])
        if rules_agendada:
            Message = self.env["gz.clinica.whatsapp.message"].sudo()
            for rec in records:
                Message._enqueue_for_consulta(rec, rules=rules_agendada)

        return records

    # ── Hook: write ──────────────────────────────────────────────────
    def write(self, vals):
        # Detectar mudança de estado ANTES do super
        old_estados = {rec.id: rec.estado for rec in self}
        old_data_hora = {rec.id: rec.data_hora for rec in self}

        result = super().write(vals)

        Message = self.env["gz.clinica.whatsapp.message"].sudo()
        Rule = self.env["gz.clinica.whatsapp.rule"].sudo()

        for rec in self:
            new_estado = vals.get("estado", old_estados.get(rec.id))
            old_estado = old_estados.get(rec.id)

            # ── Mudança de data: cancela queued e re-enfileira ───────
            if "data_hora" in vals and old_data_hora.get(rec.id) != rec.data_hora:
                Message._cancel_queued_for_consulta(rec)
                # Re-enqueue para regras agendadas (D-1, H-2 etc.)
                rules_agendadas = Rule.search([
                    ("active", "=", True),
                    ("trigger_mode", "=", "agendado"),
                ])
                if rules_agendadas:
                    # Remove constraint violações deletando as canceladas
                    # desta consulta antes de recriar
                    old_msgs = Message.search([
                        ("consulta_id", "=", rec.id),
                        ("state", "=", "cancelled"),
                    ])
                    old_msgs.unlink()
                    Message._enqueue_for_consulta(rec, rules=rules_agendadas)

            # `sudo()` em Rule e Message — automação de SISTEMA.
        #
        # Sem ele, quem muda o estado da consulta precisa de permissão
        # de leitura nas regras de WhatsApp. A enfermagem não tem, e
        # iniciar uma triagem estourava:
        #
        #   AccessError: sem permissão para acessar 'Regra de WhatsApp'
        #
        # A regra de disparo não é dado do usuário; é configuração da
        # clínica. Quem decide se a mensagem sai é a regra, não quem
        # clicou no botão. `Sequence` logo abaixo já usava sudo pela
        # mesma razão — faltava a coerência.

        # ── Mudança de estado ────────────────────────────────────
            if new_estado and new_estado != old_estado:
                # Cancelamento ou falta → mata tudo que está queued
                if new_estado in ("cancelada", "falta"):
                    Message._cancel_queued_for_consulta(rec)

                # Dispara regras de evento para o novo estado
                rules_evento = Rule.search([
                    ("active", "=", True),
                    ("trigger_mode", "=", "evento"),
                    ("trigger_estado", "=", new_estado),
                ])
                if rules_evento:
                    Message._enqueue_for_consulta(rec, rules=rules_evento)

                # Consulta finalizada → inscreve paciente em sequências
                # de drip do Whats MKT (recall, NPS, etc.)
                if new_estado == "finalizada" and rec.paciente_id:
                    Sequence = self.env["wl.sequence"].sudo()
                    Sequence._auto_enroll_partner(
                        rec.paciente_id, "consulta_finalizada",
                    )

        return result

    # ── Ação da view ─────────────────────────────────────────────────
    def action_view_whatsapp_messages(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("WhatsApp — %s") % self.name,
            "res_model": "gz.clinica.whatsapp.message",
            "view_mode": "list,form",
            "domain": [("consulta_id", "=", self.id)],
        }
