# -*- coding: utf-8 -*-
"""O que falta configurar no financeiro da unidade (B2 0811r).

Contribuição deste módulo ao ponto ``res.company._gz_pendencias()`` do gz_base: diários,
contas, categorias, produtos de serviço, impostos de venda e comissão. Moravam no gz_mcp
(ferramenta `configuracao_pendente`); textos, gravidade e ordem são os de antes — a ferramenta
devolve o mesmo (gz_mcp/tests/test_configuracao_pendente_mesma_saida.py).

Não confundir com ``gz.pendencias.financeiro`` (a tela "Pendências" do dia a dia: título vencido,
extrato sem conciliar). Aqui é configuração.
"""
from odoo import models

DIARIOS = "account.action_account_journal_form"
CATEGORIAS = "product.product_category_action_form"
PLANO = "account.action_account_form"
PRODUTOS = "sale.product_template_action"
IMPOSTOS = "account.action_tax_form"


class ResCompanyPendenciasFinanceiro(models.Model):
    _inherit = "res.company"

    def _gz_pendencias(self):
        return self._gz_pendencias_somar(
            super()._gz_pendencias(), self._gz_pendencias_financeiro,
            "verificações de diários, contas, produtos, impostos e comissão (gz_financeiro_br)")

    def _gz_pendencias_financeiro(self):
        self.ensure_one()
        empresa = self
        itens = []

        def anotar(chave, area, o_que, onde, gravidade="impede", acao=None, sequencia=30):
            itens.append(self._gz_pendencia(chave, area, o_que, onde, gravidade, acao,
                                            sequencia))

        # ── Contábil
        Diario = self.env["account.journal"].sudo()
        for tipo, rotulo, gravidade in (
                ("bank", "banco", "impede"),
                ("sale", "venda (faturamento)", "impede"),
                ("purchase", "compra", "impede"),
                ("cash", "caixa (dinheiro)", "atrapalha")):
            if not Diario.search_count([("company_id", "=", empresa.id),
                                        ("type", "=", tipo)]):
                anotar("financeiro.diario_%s" % tipo, "Financeiro",
                       "Nenhum diário de %s" % rotulo,
                       "Faturamento → Configuração → Diários", gravidade, DIARIOS)

        # Diário apontando para conta ARQUIVADA. Aconteceu nesta base: os diários de venda e
        # compra vinham do template genérico e apontavam para contas arquivadas ao enxugar o
        # plano. A primeira fatura falharia, e a mensagem do Odoo não diria o porquê.
        mortos = Diario.search([
            ("company_id", "=", empresa.id),
            ("type", "in", ("sale", "purchase")),
        ]).filtered(
            lambda j: j.default_account_id and not j.default_account_id.active)
        for j in mortos:
            anotar("financeiro.diario_conta_arquivada.%s" % j.id, "Financeiro",
                   "Diário %s aponta para conta arquivada (%s) — a "
                   "fatura vai falhar" % (j.name, j.default_account_id.display_name),
                   "Faturamento → Configuração → Diários", acao=DIARIOS)

        # Diário SEM conta padrão (26/09/2026): toda linha lançada sem produto e sem conta é
        # recusada pelo banco.
        for j in Diario.search([
                ("company_id", "=", empresa.id),
                ("type", "in", ("sale", "purchase")),
                ("default_account_id", "=", False)]):
            anotar("financeiro.diario_sem_conta.%s" % j.id, "Financeiro",
                   "Diário %s sem conta padrão — linha lançada sem produto "
                   "e sem conta é recusada" % j.name,
                   "Faturamento → Configuração → Diários", "atrapalha", DIARIOS)

        # Categoria de produto com conta ARQUIVADA ou SEM conta, NESTA empresa (a conta da
        # categoria é por empresa). A categoria PADRÃO é verificada mesmo sem produtos
        # (26/09/2026: na IÇA e na GPR ela estava sem conta e a verificação calava).
        Categoria = self.env["product.category"].sudo().with_company(empresa)
        padrao = self.env.ref("product.product_category_all", raise_if_not_found=False)
        for cat in Categoria.search([]):
            for campo, rotulo in (
                    ("property_account_income_categ_id", "receita"),
                    ("property_account_expense_categ_id", "despesa")):
                conta = cat[campo]
                if conta and not conta.active:
                    anotar("financeiro.categoria_conta_arquivada.%s.%s" % (cat.id, rotulo),
                           "Financeiro",
                           "Categoria %s: conta de %s arquivada (%s) — "
                           "produto sem conta própria não fatura" % (
                               cat.complete_name, rotulo, conta.display_name),
                           "Inventário/Faturamento → Configuração → "
                           "Categorias de produtos", acao=CATEGORIAS)
                elif not conta and (cat.product_count or cat == padrao):
                    anotar("financeiro.categoria_sem_conta.%s.%s" % (cat.id, rotulo),
                           "Financeiro",
                           "Categoria %s sem conta de %s, e com produtos" % (
                               cat.complete_name, rotulo),
                           "Inventário/Faturamento → Configuração → "
                           "Categorias de produtos", "atrapalha", CATEGORIAS)

        Conta = self.env["account.account"].sudo()
        if not Conta.search_count([("company_ids", "in", [empresa.id]),
                                   ("account_type", "=", "asset_cash")]):
            anotar("financeiro.conta_caixa", "Financeiro",
                   "Nenhuma conta de caixa/banco própria — o Odoo não "
                   "permite compartilhá-las entre empresas",
                   "Faturamento → Configuração → Plano de contas", acao=PLANO)

        # ── Faturamento: produto é o que vira linha de nota
        Produto = self.env["product.template"].sudo()
        servicos = Produto.search([
            ("type", "=", "service"), ("sale_ok", "=", True),
            ("company_id", "in", (empresa.id, False)),
        ])
        if not servicos:
            anotar("faturamento.sem_servico", "Faturamento",
                   "Nenhum produto de serviço — sem produto não há "
                   "linha de fatura, e sem linha não há nota",
                   "Vendas → Produtos", acao=PRODUTOS, sequencia=40)
        else:
            sem_receita = servicos.filtered(
                lambda p: not p.property_account_income_id
                and not p.categ_id.property_account_income_categ_id)
            if sem_receita:
                anotar("faturamento.servico_sem_receita", "Faturamento",
                       "%s produto(s) de serviço sem conta de receita — "
                       "o lançamento cai na conta padrão do diário e a "
                       "DRE mistura tudo" % len(sem_receita),
                       "Vendas → Produtos → Contabilidade", "atrapalha", PRODUTOS, 40)
            sem_imposto = servicos.filtered(lambda p: not p.taxes_id)
            if sem_imposto:
                anotar("faturamento.servico_sem_imposto", "Faturamento",
                       "%s produto(s) de serviço sem imposto de venda — "
                       "a nota sai sem destaque" % len(sem_imposto),
                       "Vendas → Produtos → Geral", "atrapalha", PRODUTOS, 40)

        # ── Fiscal: imposto de venda
        Imposto = self.env["account.tax"].sudo()
        impostos_venda = Imposto.search([
            ("company_id", "=", empresa.id), ("type_tax_use", "=", "sale"),
        ])
        if not impostos_venda:
            anotar("fiscal.sem_imposto_venda", "Fiscal",
                   "Nenhum imposto de venda configurado",
                   "Faturamento → Configuração → Impostos", acao=IMPOSTOS, sequencia=50)
        else:
            sem_conta = impostos_venda.filtered(
                lambda t: t.amount and not any(
                    l.account_id for l in t.invoice_repartition_line_ids
                    if l.repartition_type == "tax"))
            if sem_conta:
                anotar("fiscal.imposto_sem_conta", "Fiscal",
                       "%s imposto(s) com alíquota mas SEM conta de "
                       "recolhimento — o Odoo calcula o valor e não "
                       "sabe onde lançar" % len(sem_conta),
                       "Faturamento → Configuração → Impostos → "
                       "Distribuição", acao=IMPOSTOS, sequencia=50)

        # ── Comissão (commission_oca, que vem pelo account_commission_oca)
        if not self.env["commission"].sudo().search_count([]):
            anotar("comissao.sem_tipo", "Comissão", "Nenhum tipo de comissão",
                   "Faturamento → Comissões → Configuração", "atrapalha",
                   "commission_oca.action_commission", 80)
        if not self.env["res.partner"].sudo().search_count([("agent", "=", True)]):
            anotar("comissao.sem_representante", "Comissão", "Nenhum representante marcado",
                   "Faturamento → Comissões → Representantes", "atrapalha",
                   "commission_oca.action_agent_form", 80)
        return itens
