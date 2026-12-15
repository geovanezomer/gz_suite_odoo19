# -*- coding: utf-8 -*-
"""Integração da onda 2 (24/11/2026): a consulta marcada volta ao convênio quando a pessoa volta.

D3 (O2A): ao cancelar o contrato, as consultas MARCADAS de quem perde o convênio ficam "particular" (o padrão) —
`convenio_id` vazio, escolha `particular` gravada na consulta. Pela máxima do dono (24/11 19:09: facilitar a entrada,
ninguém fica de fora), quando essa pessoa entra numa família nova (dependente de outro titular, titular, readesão) a
consulta futura não pode exigir que a recepção religue o convênio à mão: aqui ela recalcula convênio e carteirinha pela
regra única da consulta (`_gz_convenio_e_carteirinha`), só nas consultas que o cancelamento pôs como particular.
"""
from odoo import _, api, fields, models


class PacienteConvenioConsultasVolta(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    @api.model_create_multi
    def create(self, vals_list):
        vinculos = super().create(vals_list)
        vinculos._gz_religar_consultas_particulares()
        return vinculos

    def write(self, vals):
        resultado = super().write(vals)
        if vals.get("ativo") or ("aguardando_aprovacao" in vals and not vals["aguardando_aprovacao"]):
            self._gz_religar_consultas_particulares()
        return resultado

    @api.private
    def _gz_religar_consultas_particulares(self):
        vivos = self.sudo().filtered(lambda v: v.ativo and not v.aguardando_aprovacao)
        if not vivos:
            return
        Consulta = self.env["gz.clinica.consulta"].sudo()
        consultas = Consulta.search([
            ("paciente_id", "in", vivos.paciente_id.ids),
            ("estado", "=", "agendada"),
            ("data_hora", ">=", fields.Datetime.now()),
            ("gz_saida_convenio_escolha", "=", "particular"),
            ("convenio_id", "=", False),
        ])
        for consulta in consultas:
            consulta.write({"gz_carteirinha_id": False})
            convenio, carteirinha = consulta._gz_convenio_e_carteirinha()
            if not convenio:
                continue
            consulta.write({"convenio_id": convenio.id, "gz_carteirinha_id": carteirinha.id or False})
            consulta.message_post(body=_(
                "A pessoa voltou a ter convênio (%s): a consulta marcada deixou de ser particular.")
                % convenio.display_name, subtype_xmlid="mail.mt_note")
