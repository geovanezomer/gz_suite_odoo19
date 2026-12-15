# -*- coding: utf-8 -*-
"""Assistentes de suspensão e reajuste.

São wizards e não botões diretos porque as duas operações exigem
informação que só existe fora do sistema: o motivo da suspensão e o
índice acumulado do período. Botão que executa sem perguntar produziria
suspensão sem motivo e reajuste com percentual chutado — os dois defeitos
que este módulo existe para evitar.
"""
from odoo import _, fields, models
from odoo.exceptions import UserError


class GzContratoSuspenderWizard(models.TransientModel):
    _name = "gz.contrato.suspender.wizard"
    _description = "Suspender contrato recorrente"

    contrato_id = fields.Many2one(
        "account.recurring.invoice", string="Contrato", required=True,
        readonly=True)
    motivo = fields.Char(
        string="Motivo", required=True,
        help="Fica registrado no contrato e no histórico. Suspensão sem "
             "motivo vira suspensão esquecida.")
    suspenso_ate = fields.Date(
        string="Retomar em",
        help="Data em que o faturamento volta sozinho. Em branco, a "
             "retomada é manual — e costuma ser esquecida.")

    def action_confirmar(self):
        self.ensure_one()
        self.contrato_id.write({
            "gz_suspenso": True,
            "gz_suspenso_motivo": self.motivo,
            "gz_suspenso_ate": self.suspenso_ate,
        })
        self.contrato_id.message_post(body=_(
            "Faturamento suspenso%(ate)s. Motivo: %(motivo)s"
        ) % {
            "ate": (_(" até %s") % self.suspenso_ate
                    if self.suspenso_ate else _(" por prazo indeterminado")),
            "motivo": self.motivo,
        })
        return {"type": "ir.actions.act_window_close"}


class GzContratoReajusteWizard(models.TransientModel):
    _name = "gz.contrato.reajuste.wizard"
    _description = "Reajustar contrato recorrente"

    contrato_id = fields.Many2one(
        "account.recurring.invoice", string="Contrato", required=True,
        readonly=True)
    indice = fields.Selection(
        related="contrato_id.gz_reajuste_indice", readonly=True)
    percentual = fields.Float(
        string="Percentual acumulado (%)", required=True, digits=(6, 4),
        help="Acumulado do índice no período, consultado na fonte oficial "
             "(FGV para IGP-M, IBGE para IPCA e INPC).\n\n"
             "O sistema não busca o índice de propósito: um número "
             "desatualizado gravado num contrato vira cobrança indevida "
             "que ninguém percebe até o cliente conferir.")
    observacao = fields.Char(
        string="Observação",
        help="Ex.: negociado 50% do índice, ou congelado por acordo.")
    valor_atual = fields.Monetary(
        string="Valor atual", compute="_compute_previa",
        currency_field="currency_id")
    valor_reajustado = fields.Monetary(
        string="Valor após o reajuste", compute="_compute_previa",
        currency_field="currency_id")
    currency_id = fields.Many2one(
        "res.currency", related="contrato_id.currency_id", readonly=True)

    def _compute_previa(self):
        for rec in self:
            atual = sum(
                l.quantity * l.price_unit for l in rec.contrato_id.line_ids)
            rec.valor_atual = atual
            rec.valor_reajustado = round(
                atual * (1 + (rec.percentual or 0.0) / 100.0), 2)

    def action_confirmar(self):
        self.ensure_one()
        if self.percentual <= -100:
            raise UserError(_(
                "Percentual inválido: reduziria o contrato a zero ou "
                "menos."))
        self.contrato_id.gz_aplicar_reajuste(
            self.percentual, observacao=self.observacao)
        self.contrato_id.message_post(body=_(
            "Contrato reajustado em %(pct).4f%% (%(indice)s): "
            "%(antes).2f → %(depois).2f. %(obs)s"
        ) % {
            "pct": self.percentual,
            "indice": dict(
                self.contrato_id._fields["gz_reajuste_indice"].selection
            ).get(self.indice, "—"),
            "antes": self.valor_atual,
            "depois": self.valor_reajustado,
            "obs": self.observacao or "",
        })
        return {"type": "ir.actions.act_window_close"}
