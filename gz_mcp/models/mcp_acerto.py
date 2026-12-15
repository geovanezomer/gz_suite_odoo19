# -*- coding: utf-8 -*-
"""Acerto em bloco com fornecedor.

O caso
------
Motorista abastece todo dia; o posto emite uma NF-e por abastecimento e
cobra uma vez no fim do mês, com um relatório. Doze notas, um pagamento.

Duas ferramentas para isso:

``acerto_fornecedor`` responde "quanto devo ao posto e em quantas notas",
que é o número a bater contra o relatório que ele mandou. Quando a soma
fecha, a conferência item a item vira exceção em vez de rotina — e quando
não fecha, a diferença é a informação: falta nota que a Receita tem e o
relatório não, ou o contrário.

``titulos_pagar_bloco`` cria **um** pagamento conciliado com todos.
Consolidar a liquidação, nunca o documento: cada NF-e tem chave própria e
o crédito é por documento.
"""
import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolAcerto(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("acerto_fornecedor")
    def _gz_acerto_fornecedor(self, params):
        """Total em aberto de um parceiro, com as notas que o compõem."""
        AML = self._gz_env("account.move.line", "read")
        Partner = self._gz_env("res.partner", "read")

        parceiro = self._gz_parceiro_de(params, Partner)
        natureza = (params.get("natureza") or "pagar").lower()
        tipo_conta = ("liability_payable" if natureza == "pagar"
                      else "asset_receivable")

        dominio = [
            ("partner_id", "=", parceiro.id),
            ("account_id.account_type", "=", tipo_conta),
            ("parent_state", "=", "posted"),
            ("reconciled", "=", False),
            ("amount_residual", "!=", 0),
            ("company_id", "in", self._gz_empresas_da_chamada().ids),
        ]
        if params.get("emissao_de"):
            dominio.append(("move_id.invoice_date", ">=", params["emissao_de"]))
        if params.get("emissao_ate"):
            dominio.append(
                ("move_id.invoice_date", "<=", params["emissao_ate"]))

        titulos = AML.search(dominio, order="date_maturity, id")
        if not titulos:
            return {
                "sucesso": True,
                **self._gz_bloco_empresas(),
                "parceiro": parceiro.display_name,
                "quantidade": 0,
                "total": 0.0,
                "mensagem": _("Nenhum título em aberto para este parceiro."),
            }

        hoje = fields.Date.context_today(self)
        total = sum(abs(float(t.amount_residual)) for t in titulos)
        vencimentos = sorted({
            str(t.date_maturity) for t in titulos if t.date_maturity})

        return {
            "sucesso": True,
            **self._gz_bloco_empresas(),
            "parceiro": parceiro.display_name,
            "documento": parceiro.vat or "",
            "quantidade": len(titulos),
            "total": round(total, 2),
            "vencidos": sum(
                1 for t in titulos
                if t.date_maturity and t.date_maturity < hoje),
            "vencimentos_distintos": vencimentos,
            "mesmo_vencimento": len(vencimentos) == 1,
            "titulos": [{
                "move_line_id": t.id,
                "move_id": t.move_id.id,
                "documento": t.move_id.name or "",
                "emissao": str(t.move_id.invoice_date or ""),
                "vencimento": str(t.date_maturity or ""),
                "valor": abs(float(t.amount_residual)),
                "empresa": t.company_id.name,
            } for t in titulos],
            "orientacao": _(
                "Compare este total com o relatório que o fornecedor "
                "enviou. Fechando, a conferência nota a nota é dispensável; "
                "divergindo, a diferença aponta nota faltante de um lado ou "
                "do outro.\n\n"
                "Para liquidar tudo de uma vez, use titulos_pagar_bloco com "
                "os move_line_id acima."),
            "observacao": (
                _("Os títulos têm %s vencimentos diferentes. Se o acordo é "
                  "de pagamento único no mês, vale configurar a condição de "
                  "pagamento no cadastro do parceiro — sem ela cada nota "
                  "vence na emissão e aparece como atraso que não é.")
                % len(vencimentos) if len(vencimentos) > 1 else ""),
        }

    @gz_mcp_tool("titulos_pagar_bloco")
    def _gz_titulos_pagar_bloco(self, params):
        """Cria UM pagamento conciliado com vários títulos do mesmo parceiro.

        Sem ``group_payment`` o Odoo criaria um pagamento por título, e a
        conciliação bancária passaria a ter doze linhas contra uma do
        extrato. O agrupamento é o que faz a conciliação fechar exata.
        """
        AML = self._gz_env("account.move.line", "update")
        ids = params.get("move_line_ids")
        if not ids:
            raise UserError(_(
                "Informe os move_line_ids dos títulos a pagar. Use "
                "acerto_fornecedor para listá-los e confirme com o usuário."))

        titulos = AML.browse(ids).exists().filtered(
            lambda l: not l.reconciled and l.amount_residual
            and l.parent_state == "posted")
        if not titulos:
            raise UserError(_(
                "Nenhum dos títulos informados está em aberto."))

        # Mesmas três validações da tela — um pagamento tem um
        # beneficiário, sai de uma empresa e tem uma natureza.
        parceiros = titulos.mapped("partner_id")
        if len(parceiros) > 1:
            raise UserError(_(
                "Os títulos são de %(n)s parceiros diferentes (%(lista)s). "
                "Um pagamento tem um beneficiário — faça um por parceiro."
            ) % {"n": len(parceiros),
                 "lista": ", ".join(parceiros.mapped("display_name")[:5])})
        empresas = titulos.mapped("company_id")
        if len(empresas) > 1:
            raise UserError(_(
                "Os títulos são de empresas diferentes (%s). Cada empresa "
                "paga da própria conta."
            ) % ", ".join(empresas.mapped("name")))
        if len(set(titulos.mapped("account_id.account_type"))) > 1:
            raise UserError(_(
                "A seleção mistura títulos a pagar e a receber."))

        total = round(sum(abs(float(t.amount_residual)) for t in titulos), 2)

        journal_id = params.get("journal_id")
        if journal_id:
            diario = self._gz_env("account.journal").browse(journal_id).exists()
            if not diario:
                raise UserError(_("Diário %s não encontrado.") % journal_id)
        else:
            diario = self._gz_env("account.journal").search([
                ("type", "in", ("bank", "cash")),
                ("company_id", "=", empresas.id),
            ], limit=1)
            if not diario:
                raise UserError(_(
                    "Nenhum diário de banco ou caixa configurado em %s."
                ) % empresas.name)

        self._gz_verificar_alcada(
            total,
            _("Pagamento em bloco de %(n)s título(s) — %(parceiro)s") % {
                "n": len(titulos), "parceiro": parceiros.display_name},
            documento=titulos[0].move_id,
            detalhes={
                _("Parceiro"): parceiros.display_name,
                _("Títulos"): str(len(titulos)),
                _("Total"): "%.2f" % total,
                _("Diário"): diario.display_name,
            },
        )

        registrador = self.env["account.payment.register"].sudo().with_context(
            active_model="account.move.line",
            active_ids=titulos.ids,
        ).create({
            "journal_id": diario.id,
            "group_payment": True,
            "payment_date": params.get("data")
            or fields.Date.context_today(self),
        })
        resultado = registrador.action_create_payments()

        pagamentos = self.env["account.payment"]
        if isinstance(resultado, dict) and resultado.get("res_id"):
            pagamentos = pagamentos.browse(resultado["res_id"])
        elif isinstance(resultado, dict) and resultado.get("domain"):
            pagamentos = pagamentos.search(resultado["domain"])

        titulos.invalidate_recordset(["amount_residual", "reconciled"])
        quitados = titulos.filtered("reconciled")

        return {
            "sucesso": True,
            **self._gz_bloco_empresas(),
            "parceiro": parceiros.display_name,
            "pagamento_id": pagamentos[:1].id if pagamentos else False,
            "pagamento": pagamentos[:1].name if pagamentos else "",
            "valor": total,
            "titulos_informados": len(titulos),
            "titulos_quitados": len(quitados),
            "diario": diario.display_name,
            "observacao": _(
                "Um único pagamento foi criado e conciliado com os títulos. "
                "Na conciliação bancária ele casa exato com a linha do "
                "extrato — que é o ganho de agrupar em vez de pagar um por "
                "um."),
            "aviso": (
                _("%s título(s) não ficaram quitados. Verifique se o valor "
                  "do pagamento cobriu todos.")
                % (len(titulos) - len(quitados))
                if len(quitados) < len(titulos) else ""),
        }
