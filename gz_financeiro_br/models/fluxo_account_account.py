# -*- coding: utf-8 -*-
"""Classificacao gerencial da conta para a DFC pelo metodo direto.

Fixo x variavel nao existe em plano de contas, nao existe em NF-e e nao
existe na LC 214. E decisao gerencial: alguem classifica uma vez por conta
e o sistema automatiza dali em diante.
"""
import logging
from odoo import api, fields, models

_logger = logging.getLogger(__name__)

# Chave -> (rotulo, secao). A ordem aqui e a ordem de exibicao na DFC.
LINHAS_DFC = [
    # --- operacional: entradas
    ("receb_clientes", "Recebimentos de clientes"),
    ("receitas_financeiras", "Receitas financeiras (aplicacoes)"),
    ("outras_receitas_op", "Outras receitas operacionais"),
    # --- operacional: saidas
    ("cpv", "Pagamentos a fornecedores (CPV)"),
    ("custos_fixos", "Custos fixos"),
    ("custos_variaveis", "Custos variaveis"),
    ("despesas_financeiras", "Despesas financeiras"),
    ("impostos", "Impostos pagos"),
    ("outras_saidas_op", "Outras saidas operacionais"),
    # --- investimento
    ("capex", "CapEx - imobilizado e intangivel"),
    ("invest_outros", "Outras aplicacoes de longo prazo"),
    # --- financiamento
    ("aporte_socios", "Aportes de socios"),
    ("captacao_emprestimos", "Captacao de emprestimos"),
    ("amortizacao_principal", "Amortizacao de principal"),
    ("dividendos", "Distribuicao de dividendos"),
    ("emprestimos_a_socios", "Emprestimos concedidos a socios"),
    ("devolucao_socios", "Devolucao de emprestimos de socios"),
]

# Palpite inicial a partir do account_type. Cobre o que e objetivo; deixa em
# branco justamente o que exige decisao humana (fixo x variavel x CPV).
PADRAO_POR_TIPO = {
    "asset_fixed": "capex",
    "asset_non_current": "invest_outros",
    "equity": "aporte_socios",
    "equity_unaffected": "aporte_socios",
    "liability_non_current": "captacao_emprestimos",
    "income": "outras_receitas_op",
    "income_other": "outras_receitas_op",
    "expense_direct_cost": "cpv",
    "expense_depreciation": None,  # nao passa pelo caixa
}


class AccountAccount(models.Model):
    _inherit = "account.account"

    gz_linha_dfc = fields.Selection(
        selection=LINHAS_DFC,
        string="Linha da DFC",
        help="Em que linha da Demonstracao do Fluxo de Caixa (metodo direto) "
             "os movimentos desta conta devem aparecer. Em branco, o modulo "
             "usa o tipo da conta como aproximacao.",
    )

    @api.model
    def gz_aplicar_classificacao_padrao(self, sobrescrever=False):
        """Pre-classifica as contas pelo account_type.

        Nao inventa fixo x variavel: essas contas ficam em branco de
        proposito, para aparecerem na lista do que falta decidir.
        """
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "gz_aplicar_classificacao_padrao", self.env.uid)
        dominio = [] if sobrescrever else [("gz_linha_dfc", "=", False)]
        contas = self.search(dominio)
        total = 0
        for conta in contas:
            linha = PADRAO_POR_TIPO.get(conta.account_type)
            if linha:
                conta.gz_linha_dfc = linha
                total += 1
        return {
            "classificadas": total,
            "pendentes": self.search_count([("gz_linha_dfc", "=", False)]),
        }
