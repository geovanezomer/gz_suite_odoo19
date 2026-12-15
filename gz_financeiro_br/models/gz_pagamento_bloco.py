# -*- coding: utf-8 -*-
"""Pagamento em bloco a partir da tela de títulos.

O caso que motivou
------------------
Motorista abastece todo dia; o posto emite uma NF-e por abastecimento e
cobra uma vez no fim do mês. Doze notas, um pagamento.

O Odoo resolve isso desde sempre: ``account.payment.register`` com
``group_payment`` cria **um** pagamento conciliado com N faturas. O
problema é que o recurso estava inalcançável na tela que a equipe usa —
"Contas a Pagar" opera em ``account.move.line`` e não tinha botão nenhum.

Recurso existente e inalcançável é o mesmo que recurso ausente, com o
agravante de que ninguém procura o que acha que não existe.

Por que não consolidar as notas
-------------------------------
O instinto é criar uma "nota consolidada" do mês. Seria errado: cada NF-e
é documento fiscal próprio, com chave de acesso individual, e o crédito é
por documento. Consolidar apagaria o vínculo com o XML que precisa ser
guardado cinco anos.

O que se consolida é a **liquidação**, não o documento.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def action_gz_pagar_selecionados(self):
        """Abre o registro de pagamento para as linhas selecionadas.

        Três validações antes de abrir, porque cada uma corresponde a um
        erro que o wizard não impediria e que só apareceria depois:

        **Mesmo parceiro.** Um pagamento tem um beneficiário. Selecionar
        títulos de fornecedores diferentes e mandar pagar produziria um
        pagamento atribuído a um deles, com os outros conciliados por
        baixo — e a conciliação bancária deixaria de fazer sentido.

        **Mesma empresa.** Pagamento cruzando empresas não existe: são
        entidades jurídicas distintas, com contas bancárias distintas.

        **Mesma natureza.** Misturar título a pagar com título a receber
        num pagamento só é o tipo de coisa que o Odoo aceita e depois
        ninguém entende.
        """
        abertos = self.filtered(
            lambda l: not l.reconciled and l.amount_residual
            and l.parent_state == "posted")
        if not abertos:
            raise UserError(_(
                "Nenhum dos títulos selecionados está em aberto.\n\n"
                "Títulos já quitados ou de documentos em rascunho não "
                "entram no pagamento."))

        parceiros = abertos.mapped("partner_id")
        if len(parceiros) > 1:
            raise UserError(_(
                "Os títulos são de %(n)s parceiros diferentes:\n\n%(lista)s\n\n"
                "Um pagamento tem um beneficiário. Filtre por parceiro na "
                "busca e pague um por vez — o agrupamento por fornecedor "
                "da própria tela ajuda nisso."
            ) % {
                "n": len(parceiros),
                "lista": "\n".join(
                    "• %s" % p.display_name for p in parceiros[:10]),
            })

        empresas = abertos.mapped("company_id")
        if len(empresas) > 1:
            raise UserError(_(
                "Os títulos são de empresas diferentes (%s).\n\n"
                "Cada empresa é uma entidade jurídica com contas bancárias "
                "próprias — o pagamento tem de sair de uma delas."
            ) % ", ".join(empresas.mapped("name")))

        tipos = abertos.mapped("account_id.account_type")
        if len(set(tipos)) > 1:
            raise UserError(_(
                "A seleção mistura títulos a pagar e a receber.\n\n"
                "Separe por natureza: um pagamento a fornecedor e um "
                "recebimento de cliente são operações opostas."))

        total = sum(abs(l.amount_residual) for l in abertos)
        return {
            "type": "ir.actions.act_window",
            "name": _("Pagar %(n)s título(s) — %(parceiro)s") % {
                "n": len(abertos),
                "parceiro": parceiros.display_name or "",
            },
            "res_model": "account.payment.register",
            "view_mode": "form",
            "target": "new",
            "context": {
                "active_model": "account.move.line",
                "active_ids": abertos.ids,
                # group_payment=True é o que transforma N títulos em UM
                # pagamento. Sem ele o Odoo cria um pagamento por fatura, e
                # a conciliação bancária passa a ter doze linhas contra uma
                # do extrato.
                "default_group_payment": True,
                "default_amount": total,
                "dialog_size": "medium",
            },
        }

    # ------------------------------------------------------------------
    # Resumo por parceiro no período
    # ------------------------------------------------------------------
    def action_gz_resumo_parceiro(self):
        """Total em aberto do parceiro, para conferir contra o relatório dele.

        O posto manda uma planilha com trinta abastecimentos; a caixa de
        entrada tem trinta notas. Conferir linha a linha é olho no olho —
        mas se a **soma** fecha, a conferência item a item vira exceção em
        vez de rotina.

        E quando não fecha, a diferença é a informação: falta uma nota que
        a Receita tem e o relatório não, ou o contrário.
        """
        self.ensure_one()
        parceiro = self.partner_id
        if not parceiro:
            raise UserError(_("Este título não tem parceiro definido."))

        titulos = self.search([
            ("partner_id", "=", parceiro.id),
            ("account_id.account_type", "=", self.account_id.account_type),
            ("parent_state", "=", "posted"),
            ("reconciled", "=", False),
            ("amount_residual", "!=", 0),
            ("company_id", "=", self.company_id.id),
        ])
        return {
            "type": "ir.actions.act_window",
            "name": _("%(parceiro)s — %(n)s título(s), %(total)s") % {
                "parceiro": parceiro.display_name,
                "n": len(titulos),
                "total": "%s %.2f" % (
                    self.company_id.currency_id.symbol or "",
                    sum(abs(t.amount_residual) for t in titulos)),
            },
            "res_model": "account.move.line",
            "view_mode": "list,form",
            "domain": [("id", "in", titulos.ids)],
            "context": {"create": False},
        }


class AccountMove(models.Model):
    _inherit = "account.move"

    gz_pagamento_agrupado_id = fields.Many2one(
        "account.payment", string="Pago em bloco",
        compute="_compute_gz_pagamento_agrupado", store=False,
        help="Pagamento que quitou esta fatura junto com outras. Ver quais "
             "faturas entraram no mesmo pagamento é o que permite conferir "
             "o acerto mensal com o fornecedor.")
    gz_pagamento_agrupado_count = fields.Integer(
        compute="_compute_gz_pagamento_agrupado")

    @api.depends("payment_state")
    def _compute_gz_pagamento_agrupado(self):
        for move in self:
            pagamentos = move._gz_pagamentos_conciliados()
            agrupado = pagamentos.filtered(
                lambda p: len(p._gz_faturas_conciliadas()) > 1)
            move.gz_pagamento_agrupado_id = agrupado[:1]
            move.gz_pagamento_agrupado_count = (
                len(agrupado[:1]._gz_faturas_conciliadas()) if agrupado else 0)

    def _gz_pagamentos_conciliados(self):
        """Pagamentos que quitaram (total ou parcialmente) esta fatura."""
        self.ensure_one()
        linhas = self.line_ids.filtered(
            lambda l: l.account_id.account_type in (
                "asset_receivable", "liability_payable"))
        parciais = (linhas.matched_debit_ids | linhas.matched_credit_ids)
        contrapartidas = (parciais.debit_move_id | parciais.credit_move_id)
        moves = contrapartidas.mapped("move_id") - self
        return self.env["account.payment"].search(
            [("move_id", "in", moves.ids)])

    def action_gz_ver_faturas_do_pagamento(self):
        """Abre as demais faturas quitadas no mesmo pagamento."""
        self.ensure_one()
        if not self.gz_pagamento_agrupado_id:
            raise UserError(_(
                "Esta fatura não foi paga em bloco com outras."))
        faturas = self.gz_pagamento_agrupado_id._gz_faturas_conciliadas()
        return {
            "type": "ir.actions.act_window",
            "name": _("Faturas do pagamento %s")
            % self.gz_pagamento_agrupado_id.name,
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", faturas.ids)],
            "context": {"create": False},
        }


class AccountPayment(models.Model):
    _inherit = "account.payment"

    gz_faturas_count = fields.Integer(
        string="Faturas quitadas", compute="_compute_gz_faturas_count",
        help="Quantas faturas este pagamento quitou. Mais de uma indica "
             "acerto em bloco — o caso do fornecedor que emite nota por "
             "entrega e cobra uma vez no mês.")

    @api.depends("state")
    def _compute_gz_faturas_count(self):
        for pagamento in self:
            pagamento.gz_faturas_count = len(
                pagamento._gz_faturas_conciliadas())

    def _gz_faturas_conciliadas(self):
        """Faturas que este pagamento quitou."""
        self.ensure_one()
        if not self.move_id:
            return self.env["account.move"]
        linhas = self.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type in (
                "asset_receivable", "liability_payable"))
        parciais = (linhas.matched_debit_ids | linhas.matched_credit_ids)
        contrapartidas = (parciais.debit_move_id | parciais.credit_move_id)
        return contrapartidas.mapped("move_id").filtered(
            lambda m: m.move_type in (
                "in_invoice", "in_refund", "out_invoice", "out_refund"))

    def action_gz_ver_faturas(self):
        self.ensure_one()
        faturas = self._gz_faturas_conciliadas()
        if not faturas:
            raise UserError(_(
                "Este pagamento ainda não foi conciliado com nenhuma "
                "fatura."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Faturas quitadas por %s") % self.name,
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", faturas.ids)],
            "context": {"create": False},
        }
