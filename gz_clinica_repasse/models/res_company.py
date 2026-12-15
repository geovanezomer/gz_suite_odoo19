# -*- coding: utf-8 -*-
"""Momento padrão do repasse na empresa (tarefa T9, decisões D10/Q4/Q8).

O padrão é "executado": funciona sem fatura nenhuma (Q8 — o plano não
depende do faturamento da clínica). "Recebido" só libera com a fatura do
item paga; com o faturamento da clínica desligado na unidade, nada seria
liberado — a configuração AVISA e recomenda "executado" (Q4), sem recusar.
"""
from odoo import api, fields, models

MOMENTOS_EMPRESA = [("executado", "Executado"), ("recebido", "Recebido")]


class ResCompanyRepasse(models.Model):
    _inherit = "res.company"

    gz_repasse_momento = fields.Selection(
        MOMENTOS_EMPRESA, string="Momento do repasse", default="executado",
        help="Quando o repasse é liberado nesta empresa: na execução do "
             "procedimento ou quando a fatura do item é paga. O profissional "
             "pode ter o seu próprio.")


class ResConfigSettingsRepasse(models.TransientModel):
    _inherit = "res.config.settings"

    gz_repasse_momento = fields.Selection(
        related="company_id.gz_repasse_momento", readonly=False)
    gz_repasse_comissao_instalada = fields.Boolean(
        string="Comissão OCA instalada",
        compute="_compute_gz_repasse_comissao_instalada",
        help="O módulo antigo de comissão (gz_clinica_comissao) ainda está "
             "instalado: dois motores sobre o mesmo atendimento são o "
             "caminho do pagamento em dobro.")

    @api.depends("company_id")
    def _compute_gz_repasse_comissao_instalada(self):
        instalada = bool(self.env["ir.module.module"].sudo().search_count([
            ("name", "=", "gz_clinica_comissao"),
            ("state", "in", ("installed", "to upgrade")),
        ]))
        for rec in self:
            rec.gz_repasse_comissao_instalada = instalada
