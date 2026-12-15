# -*- coding: utf-8 -*-
"""Adiar uma linha do extrato.

"Não sei o que é isto ainda." Sai da fila sem sumir: motivo no chatter,
atividade com prazo, e a linha volta sozinha na data.

Bling e Conta Azul chamam de "Ignorar". O nome aqui é mais honesto —
ignorar sugere esquecer, e uma linha de extrato esquecida é saldo que
não fecha no fim do mês.
"""
from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError


class GzAdiarLinhaWizard(models.TransientModel):
    _name = "gz.adiar.linha.wizard"
    _description = "Adiar linha do extrato"

    line_id = fields.Many2one("account.bank.statement.line", required=True,
                              readonly=True)
    descricao = fields.Char(related="line_id.payment_ref", readonly=True)
    valor = fields.Monetary(related="line_id.amount", readonly=True)
    currency_id = fields.Many2one(related="line_id.currency_id")
    motivo = fields.Char(string="Por que está adiando", required=True,
                         help="Vai para o chatter. 'Aguardando nota do "
                              "fornecedor', 'perguntar ao contador' — o "
                              "que fizer você lembrar daqui a uma semana.")
    ate = fields.Date(string="Volta à fila em", required=True,
                      default=lambda s: fields.Date.add(
                          fields.Date.context_today(s), days=7))

    def action_adiar(self):
        self.ensure_one()
        if len(self.motivo.strip()) < 5:
            raise UserError(_(
                "Escreva o motivo. Daqui a uma semana você não vai "
                "lembrar por que deixou esta linha para depois."))
        linha = self.line_id
        linha.sudo().write({
            "gz_adiada_ate": self.ate,
            "gz_adiada_motivo": self.motivo.strip(),
        })
        if "ai.tool" in self.env and hasattr(
                self.env["ai.tool"], "_gz_extrato_adiar"):
            # Reaproveita o que já existe: chatter + atividade com prazo
            try:
                self.env["ai.tool"].sudo()._gz_extrato_adiar({
                    "statement_line_id": linha.id,
                    "motivo": self.motivo,
                    "prazo": str(self.ate),
                })
            except Exception:  # noqa: BLE001
                # `Markup(...) % x` escapa o argumento e preserva a
                # tag nossa (09/09/2026). O motivo é DIGITADO pelo
                # operador: um "&" ou "<" quebraria a mensagem — e
                # mensagem quebrada no chatter não dá erro, some.
                linha.message_post(body=Markup(_(
                    "<b>Adiada até %s.</b> Motivo: %s")) % (
                        self.ate, self.motivo))
        else:
            linha.message_post(body=Markup(_(
                "<b>Adiada até %s.</b> Motivo: %s")) % (self.ate, self.motivo))
        return {"type": "ir.actions.act_window_close"}
