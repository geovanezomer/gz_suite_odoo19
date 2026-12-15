# -*- coding: utf-8 -*-
"""Melhorias PJ — auto-conferência, vigência do contrato, custo.

A COBRANÇA DA NOTA NÃO MORA MAIS AQUI (07/09/2026). Ela tinha cron,
degraus e template próprios neste arquivo — uma régua inteira
reconstruída quando o gz_automation já era o motor de comunicação da
suíte. Hoje o RH só declara o evento ("repasse sem nota") em
models/gz_rh_eventos.py; o motor decide quando cobrar, por qual
canal e o que fazer quando ninguém responde. As réguas nascem
desligadas no post_init (hooks.gz_semear_reguas_rh) e o
operador as revisa em Automações > Réguas.

O que sobrou aqui é o que é do RH e de mais ninguém:

1. AUTO-CONFERÊNCIA DO CONVERGENTE EXATO
   Nota chegou e o valor bateu ao centavo → repasse vira "conferido"
   sozinho, com carimbo no chatter. Diferença dentro da tolerância
   (gz_rh.pj_tolerancia, padrão 0.05) → botão "Aceitar diferença"
   com motivo. Acima → divergente, humano decide.

2. VIGÊNCIA DO CONTRATO PJ
   Início/fim no funcionário; o painel avisa 30 dias antes do fim.
   PJ com contrato vencido é risco real de vínculo.
"""
import logging

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

_logger = logging.getLogger(__name__)


class HrEmployeePjContrato(models.Model):
    _inherit = "hr.employee"

    gz_pj_contrato_inicio = fields.Date(
        string="Contrato PJ — início", groups="hr.group_hr_user")
    gz_pj_contrato_fim = fields.Date(
        string="Contrato PJ — fim", groups="hr.group_hr_user",
        help="O painel do RH avisa 30 dias antes do vencimento. "
             "PJ trabalhando com contrato vencido é risco de vínculo.")


class HrEmployeeCusto(models.Model):
    _inherit = "hr.employee"

    gz_custo_12m = fields.Monetary(
        string="Custo 12 meses", compute="_compute_gz_custo_12m",
        currency_field="gz_custo_currency_id",
        groups="hr.group_hr_user",
        help="Faturas de fornecedor PAGAS ao PJ deste profissional "
             "nos últimos 12 meses — repasses e comissões, ambos "
             "viram fatura, então a soma é o custo real.")
    gz_custo_currency_id = fields.Many2one(
        "res.currency", compute="_compute_gz_custo_12m")

    def _compute_gz_custo_12m(self):
        Move = self.env["account.move"].sudo()
        hoje = fields.Date.context_today(self)
        for e in self:
            e.gz_custo_currency_id = e.company_id.currency_id
            pj = e.gz_pj_partner_id
            if not pj:
                e.gz_custo_12m = 0.0
                continue
            moves = Move.search([
                ("move_type", "=", "in_invoice"),
                ("partner_id", "=", pj.id),
                ("payment_state", "in", ("paid", "in_payment")),
                ("invoice_date", ">=", hoje - relativedelta(months=12)),
            ])
            e.gz_custo_12m = sum(moves.mapped("amount_total"))

    def action_gz_ver_custo(self):
        self.ensure_one()
        if not self.gz_pj_partner_id:
            raise UserError(_("Este profissional não tem PJ vinculada."))
        hoje = fields.Date.context_today(self)
        return {
            "type": "ir.actions.act_window",
            "name": _("Custo — %s") % self.name,
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [
                ("move_type", "=", "in_invoice"),
                ("partner_id", "=", self.gz_pj_partner_id.id),
                ("invoice_date", ">=", hoje - relativedelta(months=12)),
            ],
            "context": {"search_default_group_by_invoice_date": 1},
        }


class GzRepassePj(models.Model):
    _inherit = "gz.repasse"

    gz_diferenca_aceita = fields.Boolean(
        string="Diferença aceita", readonly=True, copy=False,
        tracking=True)
    gz_diferenca_motivo = fields.Char(
        string="Motivo da diferença", readonly=True, copy=False)

    # ---------------- 2. auto-conferência ----------------
    def _gz_auto_conferir_se_exato(self):
        """Nota convergente ao centavo → conferido sozinho.

        O apurado é `_gz_total_apuravel()` (o bruto e, com a ponte da
        clínica, a produção): a mesma conta de `_compute_gz_nota_status`.
        """
        for r in self:
            if r.state != "apurado" or r.gz_nota_status != "recebida":
                continue
            apurado = r._gz_total_apuravel()
            if float_compare(r.gz_nfe_valor, apurado,
                             precision_digits=2) == 0:
                r.state = "conferido"
                r.message_post(body=_(
                    "Auto-conferido: NFS-e %s bateu ao centavo com o "
                    "apurado (R$ %.2f).") % (
                        r.gz_nfe_numero or "?", apurado))

    def action_gz_aceitar_diferenca(self):
        """Diferença pequena, decisão humana com motivo obrigatório."""
        self.ensure_one()
        tol = float(self.env["ir.config_parameter"].sudo().get_param(
            "gz_rh.pj_tolerancia", "0.05"))
        dif = abs(self.gz_nfe_diferenca)
        if dif > tol:
            raise UserError(_(
                "A diferença (R$ %.2f) passa da tolerância (R$ %.2f) "
                "— isto é divergência de verdade: corrija o repasse "
                "ou peça nota nova.") % (dif, tol))
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.pj.aceitar.diferenca",
            "view_mode": "form",
            "target": "new",
            "context": {"default_repasse_id": self.id},
        }

    # A RÉGUA DE COBRANÇA SAIU DAQUI — 07/09/2026.
    #
    # Este módulo teve por um dia cron próprio, campos de degrau,
    # dias configuráveis e template no wizard. Tudo isso já existia
    # no gz_automation, que é o motor de comunicação da suíte:
    # decide quando avisar, por qual canal, em que janela, com
    # quantos degraus e o que escalonar.
    #
    # O que o RH contribui agora são vinte linhas em
    # models/gz_rh_eventos.py: a fonte "rh.repasse_sem_nota" — o que
    # é um repasse esperando nota e onde encontrá-lo. A régua se
    # configura em Automações > Réguas, junto com todas as outras.
    #
    # Padrão da casa: domínio fornece o evento e o conteúdo;
    # gz_automation decide quando e para quem; whatsapp_mkt entrega.

class GzPjAceitarDiferenca(models.TransientModel):
    _name = "gz.pj.aceitar.diferenca"
    _description = "Aceitar diferença pequena entre nota e apurado"

    repasse_id = fields.Many2one("gz.repasse", required=True)
    diferenca = fields.Monetary(
        related="repasse_id.gz_nfe_diferenca", readonly=True)
    currency_id = fields.Many2one(
        related="repasse_id.currency_id")
    motivo = fields.Char(string="Motivo", required=True)

    def action_confirmar(self):
        self.ensure_one()
        r = self.repasse_id
        r.write({"gz_diferenca_aceita": True,
                 "gz_diferenca_motivo": self.motivo,
                 "state": "conferido"})
        r.message_post(body=_(
            "Diferença de R$ %.2f aceita por %s. Motivo: %s") % (
                abs(r.gz_nfe_diferenca), self.env.user.name,
                self.motivo))
        return {"type": "ir.actions.act_window_close"}
