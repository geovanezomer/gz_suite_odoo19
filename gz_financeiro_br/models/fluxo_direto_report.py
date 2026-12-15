# -*- coding: utf-8 -*-
"""Demonstracao do Fluxo de Caixa pelo metodo direto.

Duas ideias sustentam este arquivo.

1) Toda movimentacao de caixa e um lancamento que toca uma conta 'asset_cash'.
   Lemos as CONTRAPARTIDAS desse lancamento -- elas dizem a natureza do
   movimento. O efeito no caixa de cada contrapartida e -balance, e a soma
   fecha exatamente com a variacao das contas de caixa por partida dobrada.

2) No regime de competencia a contrapartida de um pagamento e 'Fornecedores',
   generico: a conta de energia foi tocada na FATURA, nao no pagamento. Para
   chegar em "custos fixos" x "CPV" e preciso seguir a conciliacao ate a
   fatura de origem e ratear o valor pago entre as linhas de resultado dela.
   Pagou 300 de uma fatura de 500 com 400 de energia e 100 de agua? Vao 240
   para uma linha e 60 para a outra.

   Recebimento NAO e rastreado: "Recebimentos de clientes" e a linha, e ponto.
   Rastrear quebraria a receita em contas de resultado, que nao e o que uma
   DFC pelo metodo direto mostra.
"""
import logging
from datetime import date, timedelta

from odoo import api, fields, models

# fluxo_account_account, não account_account: o arquivo foi renomeado
# na consolidação (etapa 3) para não colidir com os models já existentes
# do gz_financeiro_br. Import relativo não quebra em análise estática
# nem em compilação — só na carga do módulo.
from .fluxo_account_account import LINHAS_DFC

_logger = logging.getLogger(__name__)

ROTULOS = dict(LINHAS_DFC)

# Casos que o account_type nao separa e que podem ser resolvidos por prefixo
# de codigo de conta, sem classificar conta a conta.
PARAMETROS = {
    "impostos": "gz_fluxo.contas_impostos",
    "despesas_financeiras": "gz_fluxo.contas_financeiras",
    "receitas_financeiras": "gz_fluxo.contas_receitas_financeiras",
    "captacao_emprestimos": "gz_fluxo.contas_emprestimos_cp",
}

MESES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
         "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

# Estrutura da demonstracao. 'nao_detalhado' e 'nao_classificado' nao sao
# linhas de verdade: sao valvulas de escape que so aparecem quando ha valor,
# para que nenhum centavo suma em silencio.
ESTRUTURA = [
    {
        "chave": "operacional",
        "titulo": "Atividades operacionais",
        "subtotal": "(=) Fluxo das operacoes",
        "linhas": [
            ("receb_clientes", "(+) Recebimentos de clientes"),
            ("receitas_financeiras", "(+) Receitas financeiras (aplicacoes)"),
            ("outras_receitas_op", "(+) Outras receitas operacionais"),
            ("cpv", "(-) Pagamentos a fornecedores (CPV)"),
            ("custos_fixos", "(-) Pagamentos de custos fixos"),
            ("custos_variaveis", "(-) Pagamentos de custos variaveis"),
            ("despesas_financeiras", "(-) Despesas financeiras"),
            ("impostos", "(-) Impostos pagos"),
            ("outras_saidas_op", "(-) Outras saidas operacionais"),
            ("nao_detalhado", "(?) Pagamentos sem fatura conciliada"),
            ("nao_classificado", "(?) Contas sem linha da DFC definida"),
        ],
    },
    {
        "chave": "investimento",
        "titulo": "Atividades de investimento",
        "subtotal": "(=) Fluxo de investimento",
        "linhas": [
            ("capex", "(-) CapEx - imobilizado e intangivel"),
            ("invest_outros", "(-/+) Outras aplicacoes de longo prazo"),
        ],
    },
    {
        "chave": "financiamento",
        "titulo": "Atividades de financiamento",
        "subtotal": "(=) Fluxo de financiamento",
        "linhas": [
            ("aporte_socios", "(+) Aportes de socios"),
            ("captacao_emprestimos", "(+) Captacao de emprestimos"),
            ("amortizacao_principal", "(-) Amortizacao de principal"),
            ("dividendos", "(-) Distribuicao de dividendos"),
            ("emprestimos_a_socios", "(-) Emprestimos concedidos a socios"),
            ("devolucao_socios", "(+) Devolucao de emprestimos de socios"),
            # Catálogo gerencial (21/09/2026): mútuo entre unidades do
            # grupo não é empréstimo a sócio nem financiamento bancário.
            # Na GPR foi o maior destino do caixa em setembro.
            ("mutuo_concedido", "(-) Mutuos concedidos a outras unidades"),
            ("mutuo_recebido", "(+) Mutuos recebidos de outras unidades"),
            ("transferencias_grupo", "(-/+) Transferencias entre estabelecimentos"),
        ],
    },
]

TIPOS_RESULTADO_FATURA = (
    "income", "income_other",
    "expense", "expense_direct_cost", "expense_depreciation",
    "asset_fixed", "asset_non_current",
    "asset_current", "liability_current",
)


class GzFluxoDiretoReport(models.AbstractModel):
    """AbstractModel: nao ha tabela nem SQL view, so o metodo de calculo."""

    _name = "gz.fluxo.direto.report"
    _description = "Fluxo de Caixa - Metodo Direto"

    # ------------------------------------------------------------------
    # Configuracao
    # ------------------------------------------------------------------
    def _prefixos(self):
        param = self.env["ir.config_parameter"].sudo()
        saida = {}
        for chave, nome in PARAMETROS.items():
            bruto = param.get_param(nome, "") or ""
            saida[chave] = tuple(p.strip() for p in bruto.split(",") if p.strip())
        return saida

    @api.model
    def configurar_contas(self, valores=None):
        """Le ou grava os prefixos de conta usados como atalho."""
        param = self.env["ir.config_parameter"].sudo()
        if valores:
            for chave, nome in PARAMETROS.items():
                if chave in valores:
                    param.set_param(nome, valores[chave] or "")
        return {c: param.get_param(n, "") or "" for c, n in PARAMETROS.items()}

    # ------------------------------------------------------------------
    # Classificacao de uma conta
    # ------------------------------------------------------------------
    def _linha_da_sigla(self, sigla, efeito):
        """Sigla do catálogo gerencial → linha da DFC (CPC 03).

        Rede e material são CPV; pessoal, ocupação, terceiros, manutenção
        e administrativas são fixos; veículos e marketing variam com a
        operação. Os de sentido duplo — financeiro, sócio, mútuo,
        financiamento — escolhem a linha pelo sinal do efeito no caixa.
        """
        if not sigla:
            return False
        entra = efeito >= 0
        fixo = {"REC": "receb_clientes",
                "DED": "impostos", "IRCS": "impostos", "TRIB": "impostos",
                "REDE": "cpv", "MAT": "cpv",
                "CLT": "custos_fixos", "PLAB": "custos_fixos",
                "OCUP": "custos_fixos", "TERC": "custos_fixos",
                "MANUT": "custos_fixos", "ADM": "custos_fixos",
                "VEIC": "custos_variaveis", "MKT": "custos_variaveis",
                "CONT": "outras_saidas_op", "INV": "capex",
                "TRF": "transferencias_grupo"}
        if sigla in fixo:
            return fixo[sigla]
        return {
            "FIN": "receitas_financeiras" if entra else "despesas_financeiras",
            "NOP": "outras_receitas_op" if entra else "outras_saidas_op",
            "SOC": "aporte_socios" if entra else "dividendos",
            "MUT": "mutuo_recebido" if entra else "mutuo_concedido",
            "FINAN": ("captacao_emprestimos" if entra
                      else "amortizacao_principal"),
        }.get(sigla, False)

    def _linha_da_conta(self, info, efeito, prefixos):
        """Cascata: campo na conta -> prefixo configurado -> account_type."""
        linha_manual, account_type, code = info[:3]

        if linha_manual:
            return linha_manual
        # Sigla gerencial da conta (21/09/2026): o mesmo mapa da DRE
        # gerencial e do Caminho do Dinheiro, antes do prefixo — o
        # catálogo é a classificação da casa; o prefixo fica de atalho.
        pela_sigla = self._linha_da_sigla(
            info[3] if len(info) > 3 else False, efeito)
        if pela_sigla:
            return pela_sigla

        codigo = code or ""
        for chave, lista in prefixos.items():
            if lista and codigo.startswith(lista):
                return chave

        if account_type == "asset_fixed":
            return "capex"
        if account_type == "asset_non_current":
            return "invest_outros"
        if account_type in ("equity", "equity_unaffected"):
            return "aporte_socios" if efeito >= 0 else "dividendos"
        if account_type == "liability_non_current":
            return "captacao_emprestimos" if efeito >= 0 else "amortizacao_principal"
        if account_type in ("income", "income_other"):
            return "outras_receitas_op"
        if account_type in ("expense", "expense_direct_cost"):
            return "outras_saidas_op"

        return "nao_classificado"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _empresas(self):
        return self.env.companies.ids or [self.env.company.id]

    def _info_contas(self, ids_conta):
        """gz_linha_dfc, account_type e code pelo ORM.

        `code` nunca em SQL: a partir da 18 e company-dependent (jsonb) e a
        leitura direta da coluna quebra.
        """
        if not ids_conta:
            return {}
        contas = self.env["account.account"].browse(list(ids_conta)).exists()
        return {c.id: (c.gz_linha_dfc, c.account_type, c.code or "",
                       c.gz_sigla_gerencial) for c in contas}

    def _colunas(self, ano, granularidade):
        hoje = fields.Date.context_today(self)
        if granularidade == "anual":
            faixas = [(date(ano, 1, 1), date(ano, 12, 31), str(ano))]
        elif granularidade == "trimestral":
            faixas = []
            for t in range(4):
                mi = t * 3 + 1
                ini = date(ano, mi, 1)
                fim = (date(ano + 1, 1, 1) if t == 3 else date(ano, mi + 3, 1)) - timedelta(days=1)
                faixas.append((ini, fim, "T%d" % (t + 1)))
        else:
            faixas = []
            for m in range(1, 13):
                ini = date(ano, m, 1)
                fim = (date(ano + 1, 1, 1) if m == 12 else date(ano, m + 1, 1)) - timedelta(days=1)
                faixas.append((ini, fim, MESES[m - 1]))

        return [
            {"rotulo": r, "ini": i, "fim": f,
             "futuro": i > hoje, "corrente": i <= hoje <= f}
            for i, f, r in faixas
        ]

    def _saldo_caixa_ate(self, data_limite):
        dominio = [
            ("account_id.account_type", "=", "asset_cash"),
            ("parent_state", "=", "posted"),
            ("company_id", "in", self._empresas()),
            ("date", "<", data_limite),
        ]
        Linha = self.env["account.move.line"]
        try:
            res = Linha._read_group(dominio, [], ["balance:sum"])
            return (res[0][0] or 0.0) if res else 0.0
        except Exception:  # pragma: no cover
            _logger.warning("Fallback do saldo de caixa", exc_info=True)
            return sum(Linha.search(dominio).mapped("balance"))

    # ------------------------------------------------------------------
    # Coleta do realizado
    # ------------------------------------------------------------------
    def _contrapartidas_de_caixa(self, dt_ini, dt_fim):
        """Contrapartidas de todo lancamento publicado que tocou o caixa.

        SQL cru e deliberado: a subconsulta de moves que tocam caixa nao sai
        bem pelo ORM. O filtro de empresa e explicito justamente porque SQL
        cru nao passa pelas regras de registro.
        """
        self.env.cr.execute("""
            WITH mov_caixa AS (
                SELECT DISTINCT aml.move_id, aml.date
                  FROM account_move_line aml
                  JOIN account_account aa ON aa.id = aml.account_id
                  JOIN account_move    am ON am.id = aml.move_id
                 WHERE aa.account_type = 'asset_cash'
                   AND am.state = 'posted'
                   AND am.company_id IN %(empresas)s
                   AND aml.date BETWEEN %(ini)s AND %(fim)s
            )
            SELECT aml.id           AS linha,
                   mc.date          AS data,
                   aml.account_id   AS conta,
                   aa.account_type  AS tipo,
                   aml.balance      AS balance
              FROM mov_caixa mc
              JOIN account_move_line aml ON aml.move_id = mc.move_id
              JOIN account_account   aa  ON aa.id = aml.account_id
             WHERE aa.account_type <> 'asset_cash'
        """, {"empresas": tuple(self._empresas()), "ini": dt_ini, "fim": dt_fim})
        return self.env.cr.fetchall()

    def _rateio_das_faturas(self, ids_linha):
        """Para cada linha de pagamento, devolve como o valor se reparte.

        Segue account.partial.reconcile ate a linha de fornecedor da fatura,
        pega as linhas de resultado dessa fatura e rateia proporcionalmente.

        Retorna {id_pagamento: [(id_conta, fracao)]} e {id_pagamento: valor
        efetivamente conciliado}, para saber o quanto ficou sem detalhe.
        """
        if not ids_linha:
            return {}, {}

        partials = self.env["account.partial.reconcile"].search([
            "|", ("debit_move_id", "in", ids_linha), ("credit_move_id", "in", ids_linha),
        ])
        if not partials:
            return {}, {}

        ligacoes, ids_fatura = {}, set()
        for p in partials:
            for lado, outro in ((p.debit_move_id, p.credit_move_id),
                                (p.credit_move_id, p.debit_move_id)):
                if lado.id in ids_linha and outro:
                    ligacoes.setdefault(lado.id, []).append((outro.id, p.amount or 0.0))
                    ids_fatura.add(outro.id)

        if not ligacoes:
            return {}, {}

        linhas_fatura = self.env["account.move.line"].browse(list(ids_fatura)).exists()
        move_da_linha = {l.id: l.move_id.id for l in linhas_fatura}

        # move da fatura -> composicao percentual pelas contas de resultado
        composicao = {}
        for move in linhas_fatura.mapped("move_id"):
            relevantes = move.line_ids.filtered(
                lambda l: l.account_id.account_type in TIPOS_RESULTADO_FATURA
            )
            total = sum(abs(l.balance) for l in relevantes)
            if not total:
                continue
            # Chave (conta, sigla do PRODUTO) — 21/09/2026. A sigla vem da
            # categoria do produto da linha ("[OCUP] Aluguel...") e decide
            # a linha da DFC antes da conta.
            Motor = self.env["gz.relatorio.gerencial"]
            cache = {}
            agregado = {}
            for l in relevantes:
                chave = (l.account_id.id,
                         Motor._sigla_categoria(l.product_id.categ_id, cache))
                agregado[chave] = agregado.get(chave, 0.0) + abs(l.balance)
            composicao[move.id] = [(c, v / total) for c, v in agregado.items()]

        rateio, conciliado = {}, {}
        for id_pag, ligados in ligacoes.items():
            partes, soma = {}, 0.0
            for id_linha_fat, valor in ligados:
                comp = composicao.get(move_da_linha.get(id_linha_fat))
                if not comp:
                    continue
                soma += valor
                for id_conta, fracao in comp:
                    partes[id_conta] = partes.get(id_conta, 0.0) + valor * fracao
            if soma and partes:
                rateio[id_pag] = [(c, v / soma) for c, v in partes.items()]
                conciliado[id_pag] = soma
        return rateio, conciliado

    def _previsto(self, dt_ini, dt_fim):
        """Titulos em aberto com vencimento no periodo. B1 puro."""
        self.env.cr.execute("""
            SELECT aml.date_maturity, aa.account_type, aml.amount_residual
              FROM account_move_line aml
              JOIN account_move    am ON am.id = aml.move_id
              JOIN account_account aa ON aa.id = aml.account_id
             WHERE am.state = 'posted'
               AND am.company_id IN %(empresas)s
               AND aml.date_maturity BETWEEN %(ini)s AND %(fim)s
               AND aml.reconciled = FALSE
               AND aml.amount_residual <> 0
               AND aa.account_type IN ('asset_receivable', 'liability_payable')
        """, {"empresas": tuple(self._empresas()), "ini": dt_ini, "fim": dt_fim})
        return self.env.cr.fetchall()

    # ------------------------------------------------------------------
    # API do dashboard
    # ------------------------------------------------------------------
    @api.model
    def get_dashboard_data(self, ano=None, granularidade="mensal", incluir_previsto=True):
        hoje = fields.Date.context_today(self)
        ano = int(ano or hoje.year)
        if granularidade not in ("mensal", "trimestral", "anual"):
            granularidade = "mensal"

        colunas = self._colunas(ano, granularidade)
        dt_ini, dt_fim = colunas[0]["ini"], colunas[-1]["fim"]
        prefixos = self._prefixos()
        n = len(colunas)
        limites = [(c["ini"], c["fim"]) for c in colunas]

        def indice(d):
            for i, (ini, fim) in enumerate(limites):
                if ini <= d <= fim:
                    return i
            return None

        balde = {}

        def lancar(linha, i, valor):
            if not valor:
                return
            balde.setdefault(linha, [0.0] * n)[i] += valor

        # ---- realizado
        contrapartidas = self._contrapartidas_de_caixa(dt_ini, dt_fim)
        ids_pagamento = [c[0] for c in contrapartidas if c[3] == "liability_payable"]
        rateio, conciliado = self._rateio_das_faturas(ids_pagamento)

        contas_extras = {c[0] for partes in rateio.values() for c, _ in partes}
        info = self._info_contas({c[2] for c in contrapartidas} | contas_extras)

        for id_linha, data, id_conta, tipo, balance in contrapartidas:
            i = indice(data)
            if i is None:
                continue
            efeito = -(balance or 0.0)

            # Recebimento de cliente: linha unica, sem rastrear a fatura.
            if tipo == "asset_receivable":
                lancar("receb_clientes", i, efeito)
                continue

            # Pagamento a fornecedor: rateia pelas linhas da fatura de origem.
            if tipo == "liability_payable":
                partes = rateio.get(id_linha)
                if partes and efeito:
                    proporcao = min(1.0, conciliado.get(id_linha, 0.0) / abs(efeito))
                    detalhado = efeito * proporcao
                    for (id_conta_fat, sigla_prod), fracao in partes:
                        linha = self._linha_da_sigla(sigla_prod, detalhado) \
                            or self._linha_da_conta(
                                info.get(id_conta_fat, (False, "", "")),
                                detalhado, prefixos)
                        lancar(linha, i, detalhado * fracao)
                    lancar("nao_detalhado", i, efeito - detalhado)
                else:
                    lancar("nao_detalhado", i, efeito)
                continue

            # Demais contrapartidas: classificacao direta.
            linha = self._linha_da_conta(info.get(id_conta, (False, tipo, "")), efeito, prefixos)
            lancar(linha, i, efeito)

        # ---- previsto
        if incluir_previsto:
            for data, tipo, residual in self._previsto(dt_ini, dt_fim):
                i = indice(data)
                if i is None:
                    continue
                lancar("receb_clientes" if tipo == "asset_receivable" else "nao_detalhado",
                       i, residual or 0.0)

        # ---- monta secoes
        secoes, subtotais = [], {}
        for bloco in ESTRUTURA:
            linhas, soma = [], [0.0] * n
            for chave, rotulo in bloco["linhas"]:
                valores = balde.get(chave, [0.0] * n)
                if not any(valores):
                    continue
                for i in range(n):
                    soma[i] += valores[i]
                linhas.append({"chave": chave, "rotulo": rotulo,
                               "valores": valores, "total": sum(valores)})
            subtotais[bloco["chave"]] = soma
            secoes.append({
                "chave": bloco["chave"],
                "titulo": bloco["titulo"],
                "linhas": linhas,
                "subtotal": {"rotulo": bloco["subtotal"], "valores": soma, "total": sum(soma)},
            })

        variacao = [sum(subtotais[b["chave"]][i] for b in ESTRUTURA) for i in range(n)]

        saldo_abertura = self._saldo_caixa_ate(dt_ini)
        saldo_inicial, saldo_final = [], []
        corrente = saldo_abertura
        for i in range(n):
            saldo_inicial.append(corrente)
            corrente += variacao[i]
            saldo_final.append(corrente)

        # ---- amarracao com o movimento real das contas de caixa
        diferenca = 0.0
        if not incluir_previsto:
            variacao_real = self._saldo_caixa_ate(dt_fim + timedelta(days=1)) - saldo_abertura
            diferenca = round(sum(variacao) - variacao_real, 2)

        return {
            "ano": ano,
            "granularidade": granularidade,
            "incluir_previsto": incluir_previsto,
            "empresa": self.env.company.name,
            "moeda": self.env.company.currency_id.symbol or "R$",
            "atualizado_em": fields.Datetime.now().strftime("%d/%m/%Y %H:%M"),
            "colunas": [{"rotulo": c["rotulo"], "futuro": c["futuro"],
                         "corrente": c["corrente"]} for c in colunas],
            "secoes": secoes,
            "saldo_inicial": {"valores": saldo_inicial, "total": saldo_abertura},
            "variacao": {"valores": variacao, "total": sum(variacao)},
            "saldo_final": {"valores": saldo_final,
                            "total": saldo_final[-1] if saldo_final else 0.0},
            "curva": [{"rotulo": colunas[i]["rotulo"], "saldo": saldo_final[i],
                       "futuro": colunas[i]["futuro"]} for i in range(n)],
            "conferencia": {"aplicavel": not incluir_previsto, "diferenca": diferenca},
            "pendencias": self.env["account.account"].search_count([
                ("gz_linha_dfc", "=", False),
                ("gz_sigla_gerencial", "=", False),
                ("account_type", "in", list(TIPOS_RESULTADO_FATURA)),
            ]),
            "anos_disponiveis": list(range(hoje.year - 4, hoje.year + 2)),
        }
