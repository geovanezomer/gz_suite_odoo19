# -*- coding: utf-8 -*-
"""Rotinas do dia a dia: guia de imposto, adiantamento e analítica.

**Tudo aqui é wrapper sobre recurso nativo do Odoo.** Nenhum modelo
novo, nenhuma tabela. A varredura mostrou três rotinas semanais sem
caminho pelo assistente — e as três já tinham a mecânica pronta no
Odoo, faltava só a porta.

## Guia de imposto → `move_type = 'in_receipt'`

A contabilidade é externa e as guias chegam prontas. Então o problema
não é apurar imposto: é **lançar rápido** o DAS que chegou, com
vencimento, para entrar no fluxo de caixa e ser pago.

O Odoo tem o tipo exato para isso: `in_receipt`, o "recibo de compra" —
despesa sem documento fiscal do fornecedor. É o que uma guia é. Usar
`in_invoice` obrigaria a fingir que existe nota; usar lançamento de
diário tiraria a guia do contas a pagar, que é justamente onde ela
precisa aparecer.

## Adiantamento → `account.payment` sem conciliar

Pagamento a fornecedor antes da nota já é nativo: um `account.payment`
de saída que fica na conta transitória de pagamentos pendentes até
alguém casá-lo com a fatura. O Odoo faz isso desde sempre.

Não há modelo de "adiantamento" a criar. Há uma ferramenta que registra
e outra que casa depois — e a segunda usa a conciliação normal, a mesma
de qualquer pagamento.

## Analítica → `analytic_distribution` em lote

`gz.analitica.memoria` e a ponte para `account.analytic.distribution.
model` já existem. Faltava aplicar em lote e alimentar a memória com o
que foi decidido.
"""
import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolRotinas(models.Model):
    _inherit = "ai.tool"

    # ── Guia de imposto ──────────────────────────────────────────────

    @gz_mcp_tool("guia_lancar")
    def _gz_guia_lancar(self, params):
        """Lança guia de imposto como conta a pagar, em rascunho."""
        empresa = self._gz_company()
        Move = self._gz_env("account.move", "create")

        valor = abs(float(params.get("valor") or 0.0))
        if not valor:
            raise UserError(_("Informe o valor da guia."))
        vencimento = params.get("vencimento")
        if not vencimento:
            raise UserError(_(
                "Informe o vencimento.\\n\\nSem ele a guia não entra no "
                "fluxo de caixa nem no alerta de vencidos — que é a razão "
                "de lançá-la."))
        if isinstance(vencimento, str):
            vencimento = fields.Date.to_date(vencimento)

        parceiro = self._gz_parceiro_do_imposto(params, empresa)
        conta = self._gz_conta_do_imposto(params, empresa)
        competencia = params.get("competencia") or vencimento
        if isinstance(competencia, str):
            competencia = fields.Date.to_date(competencia)

        self._gz_verificar_alcada(
            valor,
            _("Guia de imposto: %s") % (params.get("descricao") or ""),
            detalhes={_("Vencimento"): str(vencimento),
                      _("Valor"): "%.2f" % valor},
        )

        # `in_receipt` — recibo de compra. É o tipo nativo para despesa
        # sem documento fiscal do fornecedor, que é exatamente o que uma
        # guia é. `in_invoice` obrigaria a fingir que existe nota.
        move = Move.create({
            "move_type": "in_receipt",
            "partner_id": parceiro.id,
            "invoice_date": competencia,
            "invoice_date_due": vencimento,
            "date": competencia,
            "ref": params.get("descricao") or "",
            "payment_reference": params.get("codigo_barras") or "",
            "company_id": empresa.id,
            "invoice_line_ids": [(0, 0, {
                "name": params.get("descricao") or _("Guia de imposto"),
                "quantity": 1,
                "price_unit": valor,
                "account_id": conta.id,
                "tax_ids": [(5, 0, 0)],  # guia não tem imposto sobre imposto
                "analytic_distribution": params.get("analytic_distribution"),
            })],
        })

        if params.get("auto_post"):
            move.action_post()

        return {
            "sucesso": True,
            "move_id": move.id,
            "nome": move.name,
            "estado": move.state,
            "parceiro": parceiro.display_name,
            "conta": "%s %s" % (conta.code, conta.name),
            "vencimento": str(vencimento),
            "valor": round(valor, 2),
            **self._gz_bloco_empresas(),
            "aviso": _(
                "Guia lançada como recibo de compra (in_receipt) — aparece "
                "em contas a pagar e no fluxo projetado. %s"
            ) % (_("POSTADA.") if params.get("auto_post")
                 else _("Em RASCUNHO: use move_lancar para postar.")),
        }

    def _gz_parceiro_do_imposto(self, params, empresa):
        """Órgão arrecadador, criado na primeira vez.

        Guia precisa de parceiro para entrar no contas a pagar, e o
        parceiro é o órgão — Receita Federal, prefeitura, INSS. Criar na
        hora evita que o operador desista da rotina por causa de um
        cadastro.
        """
        Partner = self.env["res.partner"].sudo()
        if params.get("partner_id"):
            parceiro = Partner.browse(int(params["partner_id"])).exists()
            if parceiro:
                return parceiro
        nome = (params.get("orgao") or "").strip() or _("Receita Federal")
        parceiro = Partner.search(
            [("name", "=", nome), ("supplier_rank", ">", 0)], limit=1)
        if parceiro:
            return parceiro
        return Partner.create({
            "name": nome,
            "company_type": "company",
            "supplier_rank": 1,
            "comment": _("Órgão arrecadador criado automaticamente ao "
                         "lançar guia de imposto."),
        })

    def _gz_conta_do_imposto(self, params, empresa):
        """Conta de despesa da guia, por código ou id."""
        Conta = self._gz_env("account.account", "read")
        if params.get("account_id"):
            conta = Conta.browse(int(params["account_id"])).exists()
            if conta:
                return conta
        codigo = (params.get("conta") or "").strip()
        if codigo:
            conta = Conta.search([("code", "=", codigo)], limit=1)
            if conta:
                return conta
            raise UserError(_(
                "Conta '%s' não encontrada. Use model_schema ou "
                "search_records em account.account para achar o código.")
                % codigo)
        raise UserError(_(
            "Informe a conta de despesa da guia (código ou account_id).\\n\\n"
            "Cada tributo costuma ter conta própria — DAS, INSS, ISS "
            "retido — e agrupá-los numa conta só embaralha a apuração."))

    # ── Adiantamento a fornecedor ────────────────────────────────────

    @gz_mcp_tool("adiantamento_registrar")
    def _gz_adiantamento_registrar(self, params):
        """Registra pagamento a fornecedor antes da nota chegar.

        Usa `account.payment` puro, sem fatura vinculada — que é como o
        Odoo trata adiantamento nativamente. O valor fica na conta
        transitória de pagamentos pendentes até alguém casá-lo com a
        nota, e nesse meio-tempo aparece corretamente como saída de
        caixa e como crédito com o fornecedor.
        """
        empresa = self._gz_company()
        Payment = self._gz_env("account.payment", "create")

        valor = abs(float(params.get("valor") or 0.0))
        if not valor:
            raise UserError(_("Informe o valor do adiantamento."))
        if not params.get("partner_id"):
            raise UserError(_(
                "Informe partner_id.\\n\\nAdiantamento sem fornecedor "
                "identificado não pode ser abatido depois — vira saída de "
                "caixa sem contrapartida."))

        diario = self._gz_diario_de_pagamento(params, empresa)
        data = params.get("data") or fields.Date.context_today(self)
        if isinstance(data, str):
            data = fields.Date.to_date(data)

        self._gz_verificar_alcada(
            valor,
            _("Adiantamento a fornecedor"),
            detalhes={_("Valor"): "%.2f" % valor, _("Data"): str(data)},
        )

        pagamento = Payment.create({
            "payment_type": "outbound",
            "partner_type": "supplier",
            "partner_id": int(params["partner_id"]),
            "amount": valor,
            "date": data,
            "journal_id": diario.id,
            "memo": params.get("descricao") or _("Adiantamento"),
            "company_id": empresa.id,
        })
        if params.get("auto_post", True):
            pagamento.action_post()

        return {
            "sucesso": True,
            "payment_id": pagamento.id,
            "nome": pagamento.name,
            "estado": pagamento.state,
            "fornecedor": pagamento.partner_id.display_name,
            "valor": round(valor, 2),
            "diario": diario.name,
            **self._gz_bloco_empresas(),
            "aviso": _(
                "Adiantamento registrado. Ele fica como crédito com o "
                "fornecedor até ser abatido — use adiantamento_abater "
                "quando a nota chegar."),
        }

    @gz_mcp_tool("adiantamento_abater")
    def _gz_adiantamento_abater(self, params):
        """Abate um adiantamento contra a nota que chegou.

        É conciliação comum: as linhas do pagamento e da fatura estão na
        mesma conta a pagar do fornecedor, e `reconcile()` faz o resto.
        Não há mecânica especial — o "adiantamento" é o pagamento que
        ainda não tinha par.
        """
        Payment = self._gz_env("account.payment", "update")
        Move = self._gz_env("account.move", "update")

        pagamento = Payment.browse(
            int(params.get("payment_id") or 0)).exists()
        fatura = Move.browse(int(params.get("move_id") or 0)).exists()
        if not pagamento or not fatura:
            raise UserError(_("Informe payment_id e move_id válidos."))
        if fatura.state != "posted":
            raise UserError(_(
                "A fatura precisa estar postada para receber o "
                "abatimento (estado atual: %s).") % fatura.state)
        if pagamento.partner_id != fatura.partner_id:
            raise UserError(_(
                "O adiantamento é de %(a)s e a fatura é de %(b)s. "
                "Abater entre parceiros diferentes esconderia um crédito "
                "que continua devido."
            ) % {"a": pagamento.partner_id.display_name,
                 "b": fatura.partner_id.display_name})

        linhas = (pagamento.move_id.line_ids | fatura.line_ids).filtered(
            lambda l: l.account_id.account_type in
            ("liability_payable", "asset_receivable") and not l.reconciled)
        if len(linhas.mapped("account_id")) > 1:
            raise UserError(_(
                "Pagamento e fatura estão em contas diferentes — a "
                "conciliação exige uma conta só."))
        if len(linhas) < 2:
            raise UserError(_(
                "Não há linhas em aberto para conciliar. O adiantamento "
                "pode já ter sido abatido."))

        linhas.reconcile()
        fatura.invalidate_recordset(["amount_residual", "payment_state"])
        return {
            "sucesso": True,
            "payment_id": pagamento.id,
            "move_id": fatura.id,
            "fatura": fatura.name,
            "residual": round(fatura.amount_residual, 2),
            "situacao": fatura.payment_state,
            **self._gz_bloco_empresas(),
        }

    def _gz_diario_de_pagamento(self, params, empresa):
        Diario = self._gz_env("account.journal", "read")
        if params.get("journal_id"):
            diario = Diario.browse(int(params["journal_id"])).exists()
            if diario:
                return diario
        diario = Diario.search(
            [("type", "in", ("bank", "cash")),
             ("company_id", "=", empresa.id)], limit=1)
        if not diario:
            raise UserError(_(
                "A empresa %s não tem diário de banco ou caixa.")
                % empresa.name)
        return diario

    # ── Distribuição analítica em lote ───────────────────────────────

    @gz_mcp_tool("analitica_aplicar")
    def _gz_analitica_aplicar(self, params):
        """Aplica centro de custo nas linhas de um ou mais lançamentos."""
        Move = self._gz_env("account.move", "update")
        move_ids = params.get("move_ids") or (
            [params["move_id"]] if params.get("move_id") else [])
        if not move_ids:
            raise UserError(_("Informe move_id ou move_ids."))

        distribuicao = params.get("distribuicao")
        if not distribuicao:
            raise UserError(_(
                "Informe distribuicao no formato "
                '{"id_da_conta_analitica": percentual}, ex: {"17": 100}.'))
        # Chaves em texto: o campo é JSON e o Odoo espera a chave como
        # string. Int silenciosamente não casa, e o efeito é a
        # distribuição sumir sem erro.
        distribuicao = {str(k): float(v) for k, v in distribuicao.items()}
        total = sum(distribuicao.values())
        if abs(total - 100.0) > 0.01:
            raise UserError(_(
                "A distribuição soma %(t).2f%%, não 100%%.\\n\\nNada foi "
                "gravado.") % {"t": total})

        moves = Move.browse([int(i) for i in move_ids]).exists()
        if not moves:
            raise UserError(_("Lançamento(s) não encontrado(s)."))

        so_vazias = params.get("somente_sem_distribuicao", True)
        contas = params.get("contas") or []
        alteradas = self.env["account.move.line"]
        for move in moves:
            linhas = move.line_ids.filtered(
                lambda l: l.display_type == "product"
                and l.account_id.account_type not in (
                    "liability_payable", "asset_receivable"))
            if contas:
                linhas = linhas.filtered(
                    lambda l: l.account_id.code in contas)
            if so_vazias:
                linhas = linhas.filtered(lambda l: not l.analytic_distribution)
            alteradas |= linhas

        if not alteradas:
            return {
                "afetadas": 0,
                "aviso": _(
                    "Nenhuma linha elegível. Com somente_sem_distribuicao "
                    "ligado (padrão), linhas que já têm centro de custo "
                    "são preservadas — desligue para sobrescrever."),
            }

        alteradas.write({"analytic_distribution": distribuicao})
        self._gz_aprender_analitica(alteradas, distribuicao)

        return {
            "sucesso": True,
            "movimentos": len(moves),
            "afetadas": len(alteradas),
            "distribuicao": distribuicao,
            "sobrescreveu_existentes": not so_vazias,
            **self._gz_bloco_empresas(),
            "aviso": _(
                "Distribuição aplicada. O padrão foi registrado na memória "
                "analítica — a próxima nota destas contas já vem sugerida."),
        }

    def _gz_aprender_analitica(self, linhas, distribuicao):
        """Alimenta a memória com o que acabou de ser decidido.

        Aprender aqui e não na sugestão: o que vale é a decisão que o
        humano confirmou, não a intenção. Falha no aprendizado não
        desfaz a distribuição — a memória é conveniência, o dado é o
        lançamento.
        """
        if "gz.analitica.memoria" not in self.env:
            return
        Memoria = self.env["gz.analitica.memoria"].sudo()
        try:
            # Assinatura conferida na fonte:
            # gz_registrar(partner, distribuicao, descricao, company, origem)
            # — a descrição da linha é o que identifica o padrão, não a
            # conta. Supor `account_id` como segundo argumento gravaria
            # a memória errada em silêncio.
            for linha in linhas.filtered("partner_id"):
                Memoria.gz_registrar(
                    linha.partner_id, distribuicao,
                    descricao=linha.name or "",
                    company=linha.company_id,
                    origem="uso")
        except Exception:  # noqa: BLE001
            _logger.debug("GZ MCP: memória analítica indisponível",
                          exc_info=True)
