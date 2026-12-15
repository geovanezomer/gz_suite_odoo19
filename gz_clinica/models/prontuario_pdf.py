# -*- coding: utf-8 -*-
"""Cópia do prontuário em PDF — direito do paciente (23/09/2026).

O paciente tem direito a cópia do prontuário (CFM; LGPD art. 18). Com a
inviolabilidade garantida, a cópia é só uma LEITURA do que já existe:
consultas finalizadas (SOAP e CID), prescrições, exames, atestados,
alergias e condições de saúde.

Toda impressão é REGISTRADA no log de acesso (`gz.clinica.acesso.log`) —
imprimir o prontuário é acesso a dado de saúde, tanto quanto abri-lo. Por
isso não há atalho no menu Imprimir: o botão passa pelo método, que
registra antes de gerar.

Quem imprime: papéis clínicos, recepção (é quem atende o pedido do
paciente) e administração.
"""
from odoo import _, models
from odoo.exceptions import AccessError

GRUPOS_PRONTUARIO = (
    "gz_clinica.group_medico", "gz_clinica.group_dentista",
    "gz_clinica.group_enfermagem", "gz_clinica.group_recepcao",
    "gz_clinica.group_gestor", "base.group_system",
)


class ResPartnerProntuarioPdf(models.Model):
    _inherit = "res.partner"

    def action_gz_imprimir_prontuario(self):
        self.ensure_one()
        if not any(self.env.user.has_group(g) for g in GRUPOS_PRONTUARIO):
            raise AccessError(_(
                "A cópia do prontuário é emitida pela equipe da clínica."))
        self.env["gz.clinica.acesso.log"].sudo().gz_registrar(self)
        return self.env.ref(
            "gz_clinica.action_report_prontuario").report_action(self)
