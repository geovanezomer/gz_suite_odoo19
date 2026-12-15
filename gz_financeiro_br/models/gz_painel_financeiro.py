# -*- coding: utf-8 -*-
"""Painel financeiro: os números que se olha todo dia.

Substitui o painel nativo de Faturamento, preservando os atalhos que
importam — conciliação, novo lançamento, importar extrato — e trocando os
gráficos genéricos por indicadores que dizem alguma coisa sobre esta
operação.

Um método, oito agregações
--------------------------
``get_painel_data`` devolve tudo de uma vez. Poderia ser um método por
bloco, e seriam oito requisições em vez de uma — num painel que abre a
cada login isso pesa.

Todas as agregações usam ``_read_group`` ou SQL direto sobre índices
existentes. **Nada é materializado**: para o volume de uma operação deste
tamanho, view materializada seria complexidade sem ganho — e mais uma
coisa para ficar desatualizada.

O que este painel NÃO mostra
----------------------------
EBIT e margem líquida exigem estrutura de DRE configurada. Sem ela, o
número sairia errado com aparência de certo — que é pior que não mostrar.

Quando o plano de contas tiver a estrutura, entram.
"""
import logging
from collections import defaultdict
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

# Faixas de vencimento. Mesmas do titulos_listar, e é de propósito: dois
# lugares mostrando aging com cortes diferentes fariam o operador
# desconfiar dos dois.
# Faixas de VENCIMENTO FUTURO.
#
# A versão anterior misturava "a vencer" com faixas de atraso na mesma
# barra — e são perguntas diferentes: quanto entra na semana é
# planejamento; quem me deve há 60 dias é cobrança.
#
# Agora as barras respondem só a primeira, e o vencido tem cards próprios
# com nome e dias de atraso. Cobrança se faz por nome, não por faixa.
FAIXAS = [
    ("d1_7", "Próximos 7 dias", 0, 7),
    ("d8_14", "8 a 14 dias", 8, 14),
    ("d15_30", "15 a 30 dias", 15, 30),
    ("d31_60", "31 a 60 dias", 31, 60),
    ("d60_mais", "Mais de 60 dias", 61, None),
]


#: Até este dia do mês, o painel abre no MÊS ANTERIOR — o que está sendo
#: fechado (01/10/2026). Configurável em ir.config_parameter.
PARAM_DIA_CORTE = "gz_fin.painel_dia_corte"
DIA_CORTE_PADRAO = 5
MESES_PT = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
            "agosto", "setembro", "outubro", "novembro", "dezembro"]


class GzPainelFinanceiro(models.AbstractModel):
    _name = "gz.painel.financeiro"
    _description = "Painel financeiro"

    # ------------------------------------------------------------------
    # Entrada única
    # ------------------------------------------------------------------
    @api.model
    def get_painel_data(self, meses=12, periodo=None):
        # O seletor do topo (02/10/2026): "Mês anterior", "Este mês" ou uma
        # janela de 3, 6, 12 ou 24 meses — que também dimensiona o gráfico.
        if str(periodo or "") in ("3", "6", "12", "24"):
            meses = int(periodo)
        meses = int(meses) if meses in (3, 6, 12, 24) else 12
        hoje = fields.Date.context_today(self)
        empresas = self.env.companies.ids or [self.env.company.id]
        moeda = self.env.company.currency_id

        serie = self._gz_serie_mensal(empresas, hoje, meses)
        per = self._gz_periodo(periodo, hoje)
        indicadores = self._gz_indicadores(empresas, hoje, serie, per)

        return {
            "atualizado_em": fields.Datetime.now().strftime("%d/%m/%Y %H:%M"),
            "empresa": self.env.company.name,
            "moeda": moeda.symbol or "R$",
            "meses": meses,
            "periodo": {"chave": per["chave"], "rotulo": per["rotulo"]},
            "indicadores": indicadores,
            "serie": serie,
            "aging": self._gz_aging(empresas, hoje),
            "vencidos": self._gz_vencidos(empresas, hoje),
            "despesas": self._gz_despesas_por_conta(empresas, hoje),
            "vencendo": self._gz_vencendo(empresas, hoje),
            "ultimos": self._gz_ultimos_lancamentos(empresas),
            "pendencias": self._gz_pendencias(empresas, hoje),
            # Lista vazia sem o base_account_budget ou sem orçamento
            # vigente — o template esconde o bloco inteiro nesses casos.
            "orcamento": self._gz_orcamento(empresas, hoje),
        }

    # ------------------------------------------------------------------
    # Card: menor saldo projetado
    # ------------------------------------------------------------------
    def _gz_card_ponto_minimo(self):
        """O quinto card responde a pergunta que o "Saldo em caixa" não
        responde: não quanto tenho hoje, mas o MENOR saldo dos próximos
        60 dias e quando ele ocorre — que é o número que decide
        antecipação, adiamento e retirada.

        O cálculo mora no gz_financeiro_br (curva diária, contratos
        recorrentes inclusos, ver _gz_ponto_minimo de lá). Reusamos a
        API dele em vez de duplicar a projeção aqui; o custo é montar o
        dashboard do fluxo na carga do painel, aceitável no volume de
        uma PME e mais barato que duas projeções divergindo.

        try largo de propósito: o painel principal nunca pode cair por
        causa de uma falha no cálculo da projeção — o card simplesmente
        não aparece.

        Nota: até a consolidação, o fluxo projetado era outro módulo e
        aqui havia um env.get() com verificação de ausência. Os dois
        passaram a viver no mesmo módulo, então o modelo SEMPRE existe —
        a verificação virou código morto que mentia sobre a arquitetura,
        sugerindo uma independência que deixou de haver.
        """
        Fluxo = self.env["gz.fluxo.projetado.report"]
        try:
            dados = Fluxo.get_dashboard_data(dias=60)
        except Exception:  # noqa: BLE001
            _logger.warning(
                "Painel: falha ao obter o ponto mínimo do fluxo projetado",
                exc_info=True)
            return None
        ponto = dados.get("ponto_minimo") or {}
        if not ponto:
            return None

        if ponto.get("runway_dias") is not None:
            nota = _("Caixa negativo em %(dias)s dia(s) — %(data)s",
                     dias=ponto["runway_dias"],
                     data=ponto.get("runway_data") or "")
        elif ponto.get("data"):
            nota = _("Previsto para %s · próximos 60 dias") % ponto["data"]
        else:
            nota = _("Sem títulos no horizonte de 60 dias")

        return {
            "valor": ponto.get("valor", 0.0),
            "variacao": None,
            "serie": [],
            "rotulo": _("Menor saldo projetado"),
            "nota": nota,
            "destaque": bool(ponto.get("negativo")),
        }

    # ------------------------------------------------------------------
    # Orçado vs realizado — barras de consumo por posição orçamentária
    # ------------------------------------------------------------------
    def _gz_orcamento(self, empresas, hoje):
        """Consumo de cada linha orçamentária vigente, para as barras.

        A conta do realizado NÃO reusa o practical_amount do
        base_account_budget: aquele compute tem um ``if analytic`` sem
        else e devolve zero para linha sem conta analítica — que é como
        uma PME orça. A regra completa, com os dois caminhos e a
        convenção de sinal, está em
        gz_fechamento/models/gz_fechamento_orcamento.py; aqui usamos os
        mesmos helpers via um fechamento efêmero para não duplicar SQL.

        ``pct`` compara com o orçado PROPORCIONAL ao tempo decorrido:
        50% do ano consumindo 50% do orçamento é 100% na barra — em dia,
        não "metade gasto". A barra passa de 100 quando o consumo corre
        na frente do calendário, que é o que interessa ver.
        """
        Linhas = self.env.get("budget.lines")
        Fech = self.env.get("gz.fechamento.mes")
        if Linhas is None or Fech is None:
            return []

        linhas = Linhas.sudo().search([
            ("company_id", "in", empresas),
            ("budget_id.state", "in", ("confirm", "validate", "done")),
            ("date_from", "<=", hoje),
            ("date_to", ">=", hoje),
        ])
        if not linhas:
            return []

        resultado = []
        for linha in linhas:
            teorico = Fech._gz_teorico_linha(linha, hoje)
            realizado = Fech._gz_realizado_linha(
                linha, hoje, linha.company_id.id)
            base = abs(teorico)
            pct = round(abs(realizado) / base * 100.0, 1) if base else 0.0
            resultado.append({
                "linha_id": linha.id,
                "posicao": linha.general_budget_id.name,
                "analitica": linha.analytic_account_id.name or "",
                "orcado_periodo": abs(linha.planned_amount),
                "teorico": abs(teorico),
                "realizado": abs(realizado),
                "pct": pct,
                "estourado": pct > 105.0,
                "tipo": "despesa" if linha.planned_amount < 0 else "receita",
            })
        # Piores primeiro: quem abre o painel decide pelo topo da lista.
        resultado.sort(key=lambda r: -r["pct"])
        return resultado[:8]

    # ------------------------------------------------------------------
    # 1. Série mensal — alimenta a curva e os sparklines
    # ------------------------------------------------------------------
    def _gz_serie_mensal(self, empresas, hoje, meses):
        """Receita e despesa realizadas, mês a mês.

        Realizadas, não faturadas: conta de resultado postada. É o número
        que a contabilidade reconhece, e o mesmo que aparece na DRE.
        """
        inicio = (hoje.replace(day=1)
                  - timedelta(days=31 * (meses - 1))).replace(day=1)

        self.env.cr.execute(
            """
            SELECT date_trunc('month', l.date)::date AS mes,
                   a.account_type,
                   SUM(l.balance) AS total
              FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id
              JOIN account_account a ON a.id = l.account_id
             WHERE m.state = 'posted'
               AND l.company_id = ANY(%s)
               AND l.date >= %s
               AND a.account_type IN ('income', 'income_other', 'expense',
                                      'expense_depreciation',
                                      'expense_direct_cost')
             GROUP BY 1, 2
             ORDER BY 1
            """,
            (empresas, inicio),
        )

        por_mes = defaultdict(lambda: {"receita": 0.0, "despesa": 0.0})
        for mes, tipo, total in self.env.cr.fetchall():
            chave = mes.strftime("%Y-%m")
            if tipo in ("income", "income_other"):
                # Receita é crédito: saldo negativo. Invertido para
                # aparecer positiva, que é como se lê um faturamento.
                por_mes[chave]["receita"] += -float(total or 0)
            else:
                por_mes[chave]["despesa"] += float(total or 0)

        serie, cursor = [], inicio
        while cursor <= hoje:
            chave = cursor.strftime("%Y-%m")
            dados = por_mes.get(chave, {"receita": 0.0, "despesa": 0.0})
            serie.append({
                "mes": chave,
                "rotulo": self._gz_rotulo_mes(cursor),
                "receita": round(dados["receita"], 2),
                "despesa": round(dados["despesa"], 2),
                "resultado": round(dados["receita"] - dados["despesa"], 2),
            })
            cursor = (cursor + timedelta(days=32)).replace(day=1)
        return serie[-meses:]

    # ------------------------------------------------------------------
    # Período dos cards de resultado (01/10/2026)
    # ------------------------------------------------------------------
    @api.model
    def _gz_periodo(self, periodo=None, hoje=None):
        """O mês que os cards de receita, despesa e resultado mostram — e
        a DRE do painel também: os dois nunca mostram meses diferentes.

        Sem escolha: até o dia de corte (padrão 5) abre no MÊS ANTERIOR, o
        que está sendo fechado; depois, no mês atual. No dia 1 o mês atual
        está vazio, e o painel mostrava R$ 0,00 e −100% justamente na semana
        em que o gestor mais precisa do número do mês que acabou.
        """
        hoje = hoje or fields.Date.context_today(self)
        inicio_atual = hoje.replace(day=1)
        if not periodo:
            try:
                corte = int(self.env["ir.config_parameter"].sudo().get_param(
                    PARAM_DIA_CORTE, DIA_CORTE_PADRAO))
            except (TypeError, ValueError):
                corte = DIA_CORTE_PADRAO
            periodo = "anterior" if hoje.day <= corte else "atual"
        if str(periodo) in ("3", "6", "12", "24"):
            # Janela de N meses: do 1º dia de N-1 meses atrás até hoje.
            n = int(periodo)
            di = inicio_atual - relativedelta(months=n - 1)
            fim_rotulo = "%s/%s" % (MESES_PT[inicio_atual.month - 1][:3], inicio_atual.year)
            ini_rotulo = "%s/%s" % (MESES_PT[di.month - 1][:3], di.year)
            return {"chave": str(n), "inicio": di, "fim": hoje, "em_andamento": True,
                    "janela": n, "rotulo": _("últimos %(n)s meses (%(a)s a %(b)s)") % {
                        "n": n, "a": ini_rotulo, "b": fim_rotulo}}
        if periodo == "anterior":
            di = inicio_atual - relativedelta(months=1)
        elif periodo == "atual":
            di = inicio_atual
        else:
            try:
                ano, mes = (int(x) for x in str(periodo).split("-")[:2])
                di = date(ano, mes, 1)
            except (TypeError, ValueError):
                di, periodo = inicio_atual, "atual"
            if di > inicio_atual:
                di, periodo = inicio_atual, "atual"
        andamento = di == inicio_atual
        df = hoje if andamento else di + relativedelta(months=1, days=-1)
        return {"chave": periodo, "inicio": di, "fim": df, "em_andamento": andamento,
                "janela": 0, "rotulo": "%s/%s" % (MESES_PT[di.month - 1], di.year)}

    def _gz_periodo_comparacao(self, per):
        """Com o que o período é comparado — a mesma regra nos cards e na DRE
        do painel: janela de N meses contra a janela anterior de mesmo
        tamanho; mês em andamento contra o mesmo intervalo de dias do mês
        anterior; mês fechado contra o anterior inteiro."""
        if per.get("janela"):
            n = per["janela"]
            return per["inicio"] - relativedelta(months=n), per["fim"] - relativedelta(months=n)
        if per["em_andamento"]:
            return self._gz_dre_mes_anterior(per["inicio"], per["fim"])
        return (per["inicio"] - relativedelta(months=1),
                per["inicio"] - timedelta(days=1))

    def _gz_resultado_dre(self, empresas, di, df):
        """Receita, despesa e resultado pelo MOTOR DA DRE GERENCIAL — uma
        fonte só: o painel e o relatório nunca divergem. Despesa é a
        receita menos o resultado (deduções, custos, financeiro...)."""
        permitidas = set(self.env.user.company_ids.ids)
        ids = [i for i in empresas if i in permitidas] or empresas
        dre = self.env["gz.relatorio.gerencial"].gz_dre(ids, di, df)
        valor = {l["chave"]: l["grupo"] for l in dre["linhas"]}
        receita = round(valor.get("REC", 0.0), 2)
        resultado = round(valor.get("=RP", 0.0), 2)
        return {"receita": receita, "despesa": round(receita - resultado, 2),
                "resultado": resultado}

    def _gz_rotulo_mes(self, data):
        nomes = ["jan", "fev", "mar", "abr", "mai", "jun",
                 "jul", "ago", "set", "out", "nov", "dez"]
        return "%s/%s" % (nomes[data.month - 1], data.strftime("%y"))

    # ------------------------------------------------------------------
    # 2. Indicadores do topo
    # ------------------------------------------------------------------
    def _gz_indicadores(self, empresas, hoje, serie, per=None):
        """Quatro números com variação contra o mês anterior.

        Contra o MÊS anterior, não contra o ano: comparação anual exige
        doze meses de histórico, e mostrar "vs ano passado" sobre base de
        dois meses seria inventar uma referência.
        """
        per = per or self._gz_periodo(None, hoje)
        # Uma fonte só (01/10/2026): o motor da DRE gerencial, no período
        # do painel. Comparação justa: mês fechado contra o anterior
        # INTEIRO; mês em andamento contra o MESMO INTERVALO de dias.
        atual = self._gz_resultado_dre(empresas, per["inicio"], per["fim"])
        c_di, c_df = self._gz_periodo_comparacao(per)
        anterior = self._gz_resultado_dre(empresas, c_di, c_df)

        natureza = self._gz_saldo_por_natureza(empresas)
        transito = self._gz_em_transito(empresas)
        a_conciliar = self._gz_a_conciliar(empresas)
        receber, pagar = self._gz_em_aberto(empresas)

        def variacao(agora, antes):
            """Percentual, ou None quando não há base de comparação.

            Zero anterior não vira "+100%": crescer de nada é indefinido,
            e mostrar um número ali seria ruído com cara de informação.
            """
            if antes is None or not antes:
                return None
            # Mês que acabou de começar, ainda sem lançamento: "em
            # andamento", nunca −100% (01/10/2026).
            if per["em_andamento"] and not per.get("janela") and not agora:
                return None
            return round((agora - antes) / abs(antes) * 100.0, 1)

        andamento = (_(" · mês em andamento")
                     if per["em_andamento"] and not per.get("janela") else "")
        titulo = (_(" · %s") if per.get("janela") else _(" de %s")) % per["rotulo"]
        bancos = self._gz_bancos(empresas)

        # "Menor saldo projetado" removido do painel a pedido.
        #
        # O método `_gz_card_ponto_minimo` continua no código e
        # funcionando: ele é a mesma leitura que o Fluxo de Caixa
        # Projetado mostra, e quem quiser o número tem a tela própria.
        # Tirar do painel é decisão de espaço — sete cards competindo
        # pela atenção fazem nenhum ser lido.
        extras = {}

        return {
            **extras,
            "receita": {
                "valor": atual["receita"],
                "variacao": variacao(
                    atual["receita"], anterior["receita"] if anterior else None),
                "serie": [m["receita"] for m in serie],
                "rotulo": _("Receita") + titulo,
                "nota": _("DRE gerencial%s") % andamento,
            },
            "despesa": {
                "valor": atual["despesa"],
                "variacao": variacao(
                    atual["despesa"], anterior["despesa"] if anterior else None),
                "serie": [m["despesa"] for m in serie],
                "rotulo": _("Despesa") + titulo,
                "nota": _("Custos e despesas (DRE gerencial)%s") % andamento,
                # Despesa subindo é ruim: a seta verde do card de receita
                # seria vermelha aqui com o mesmo número.
                "inverter_cor": True,
            },
            "saldo": {
                "valor": natureza["caixa"],
                "variacao": None,
                "serie": [],
                "rotulo": _("Saldo em caixa"),
                "nota": _("Dinheiro e cheques em carteira"),
            },
            # SALDO EM BANCO, depois do caixa e SÓ O CONCILIADO.
            #
            # É o número que bate com o extrato — o que o banco diz que
            # você tem. O que entrou e ainda não foi conciliado aparece
            # no card "A conciliar", separado de propósito: somar os
            # dois aqui daria um saldo que nenhum extrato confirma.
            # Saldo CONTÁBIL das contas bancárias (01/10/2026): o que a
            # contabilidade diz, para ser conferido contra o banco — não o
            # saldo do extrato importado. Uma linha por conta.
            "saldo_banco": {
                "valor": natureza["banco"],
                "variacao": None,
                "serie": [],
                "rotulo": _("Saldo em banco"),
                "nota": (_("Saldo contábil das contas bancárias · extrato até %s")
                         % bancos["ultimo_extrato"].strftime("%d/%m/%Y")
                         if bancos["ultimo_extrato"]
                         else _("Saldo contábil das contas bancárias")),
                "linhas": bancos["contas"],
            },
            # Card próprio, e não só uma nota no de saldo: quem tem
            # valor em trânsito precisa ver QUANTO, não só saber que
            # existe. Sem card, o número volta a ser invisível.
            # Card só aparece quando há fila. Zero linhas a conciliar
            # não é informação — é ruído ocupando espaço.
            "a_conciliar": {
                "valor": a_conciliar,
                "variacao": None,
                "serie": [],
                "rotulo": _("A conciliar"),
                "nota": _("Linhas de extrato aguardando conciliação"),
                "oculto": not a_conciliar,
                "formato": "inteiro",
            },
            # TOTAL: bancos + caixa + trânsito. Tudo.
            #
            # Sem `oculto`: antes só aparecia quando havia trânsito, e
            # o total é justamente o número que se olha primeiro. Some
            # quando não há trânsito era o inverso do útil.
            "saldo_disponivel": {
                "valor": round(natureza["banco"] + natureza["caixa"]
                               + transito, 2),
                "variacao": None,
                "serie": [],
                "rotulo": _("Total disponível"),
                # A identidade À VISTA: banco + caixa (+ a conciliar).
                "nota": (_("Banco %(b)s + caixa %(c)s + a conciliar %(t)s")
                         if transito else _("Banco %(b)s + caixa %(c)s")) % {
                    "b": self._gz_moeda(natureza["banco"]),
                    "c": self._gz_moeda(natureza["caixa"]),
                    "t": self._gz_moeda(transito)},
            },
            "resultado": {
                "valor": atual["resultado"],
                "variacao": variacao(
                    atual["resultado"],
                    anterior["resultado"] if anterior else None),
                "serie": [m["resultado"] for m in serie],
                "rotulo": _("Resultado") + titulo,
                "nota": _("Receita menos despesa"),
                "destaque": True,
            },
            "a_receber": receber,
            "a_pagar": pagar,
        }

    @staticmethod
    def _gz_moeda(valor):
        texto = "{:,.2f}".format(valor or 0.0).replace(",", "X").replace(".", ",").replace("X", ".")
        return "R$ " + texto

    def _gz_bancos(self, empresas):
        """Uma linha por conta bancária (diário do tipo banco), com o saldo
        contábil postado, e a data da última linha de extrato importada."""
        diarios = self.env["account.journal"].sudo().search([
            ("type", "=", "bank"), ("company_id", "in", empresas),
            ("default_account_id", "!=", False)], order="company_id, sequence, id")
        contas = []
        for diario in diarios:
            self.env.cr.execute(
                """SELECT COALESCE(SUM(l.balance), 0.0)
                     FROM account_move_line l
                     JOIN account_move m ON m.id = l.move_id
                    WHERE m.state = 'posted' AND l.company_id = %s
                      AND l.account_id = %s""",
                (diario.company_id.id, diario.default_account_id.id))
            saldo = round(float(self.env.cr.fetchone()[0] or 0.0), 2)
            contas.append({"rotulo": diario.name, "valor": saldo})
        # Com várias empresas, só o total (02/10/2026): uma linha por conta
        # de cada empresa poluía o card. Com uma, as três maiores contas.
        if len(empresas) > 1:
            contas = []
        else:
            contas = sorted(contas, key=lambda c: -abs(c["valor"]))[:3]
        # Pelo ORM, não por SQL: a linha de extrato HERDA do lançamento
        # (_inherits), e a data mora em account_move — `s.date` não é
        # coluna de account_bank_statement_line (derrubou o painel inteiro
        # na bateria de 01/10/2026).
        ultima = self.env["account.bank.statement.line"].sudo().search([
            ("company_id", "in", empresas), ("journal_id.type", "=", "bank")],
            order="date desc, id desc", limit=1)
        ultimo = ultima.date or False
        return {"contas": contas, "ultimo_extrato": ultimo}

    def _gz_contas_cheque(self, empresas):
        """Os ids das contas de cheque.

        Um método só, usado pelo saldo e pelo trânsito — se os dois
        tivessem a própria busca, uma mudança de nome de conta faria os
        números divergirem sem ninguém entender por quê.

        Pelo ORM e não por `a.code` no SQL: `account_account.code` NÃO
        É COLUNA no Odoo 19 (o código é por empresa, em
        `account_account_code_mapping`), e usá-lo derruba o painel com
        "column a.code does not exist".
        """
        return self.env["account.account"].sudo().search([
            ("company_ids", "in", empresas),
            ("name", "ilike", "cheque"),
            ("account_type", "in", ("asset_current", "asset_cash")),
        ]).ids or [0]

    def _gz_saldo_por_natureza(self, empresas):
        """Separa BANCO de DINHEIRO+CHEQUES.

        `asset_cash` sozinho junta os dois — é o tipo contábil de
        "disponibilidades", e para o Odoo banco e caixa são a mesma
        natureza. Para quem opera, não são: o dinheiro do banco você vê
        no extrato; o da gaveta você conta.

        O critério é o TIPO DO DIÁRIO, que é onde a distinção existe de
        verdade: `bank` é banco, `cash` é caixa. Conta sem diário
        vinculado — cheques a compensar, por exemplo — vai para caixa,
        porque cheque em carteira é dinheiro que está na gaveta.
        """
        # As contas de cheque são achadas pelo ORM, não por `a.code`.
        #
        # `account_account.code` NÃO É COLUNA no Odoo 19 — o código é
        # por empresa e vive em `account_account_code_mapping`. Usar
        # `a.code LIKE ...` no SQL derruba o painel inteiro com
        # "column a.code does not exist", que foi o que aconteceu.
        contas_cheque = self._gz_contas_cheque(empresas)

        self.env.cr.execute(
            """
            SELECT CASE WHEN j.type = 'bank' THEN 'banco' ELSE 'caixa' END,
                   COALESCE(SUM(l.balance), 0.0)
              FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id
              JOIN account_account a ON a.id = l.account_id
              LEFT JOIN account_journal j
                     ON j.default_account_id = a.id
                    AND j.company_id = l.company_id
             WHERE m.state = 'posted'
               AND l.company_id = ANY(%s)
               AND (a.account_type = 'asset_cash'
                    OR a.id = ANY(%s))
             GROUP BY 1
            """,
            (empresas, contas_cheque),
        )
        dados = {"banco": 0.0, "caixa": 0.0}
        for natureza, valor in self.env.cr.fetchall():
            dados[natureza] = round(float(valor or 0), 2)
        return dados

    def _gz_saldo_em_caixa(self, empresas):
        """Total das disponibilidades — banco mais caixa.

        Mantido porque outros pontos do painel usam o total.
        """
        d = self._gz_saldo_por_natureza(empresas)
        return round(d["banco"] + d["caixa"], 2)

    def _gz_a_conciliar(self, empresas):
        """Quantas linhas de extrato esperam conciliação.

        É a fila de trabalho do financeiro, e até agora era invisível:
        o link "X a conciliar" vive no painel de diários do Odoo, e esse
        painel deixou de ser alcançável quando o menu passou a abrir a
        Visão Financeira.

        Aqui o número volta para a tela onde as pessoas já estão.
        """
        return self.env["account.bank.statement.line"].sudo().search_count([
            ("company_id", "in", empresas),
            ("is_reconciled", "=", False),
        ])

    def _gz_em_transito(self, empresas):
        """Dinheiro que JÁ é seu e ainda não está na conta bancária.

        Um pagamento registrado numa fatura debita uma conta
        transitória — "Recebimentos pendentes" — e não a conta do
        banco. O valor só migra quando a linha do extrato é conciliada
        contra ele.

        Isso é o desenho correto e não deve mudar: sem a transitória,
        importar o OFX debitaria o banco uma segunda vez e o saldo
        dobraria.

        O efeito colateral é que, entre receber e conciliar, o valor
        some do card de saldo — que soma apenas contas `asset_cash`,
        enquanto as transitórias são `asset_current`. Quem olha o painel
        conclui que o dinheiro não entrou.

        Este método traz o número de volta à tela, sem tocar no
        mecanismo.

        CHEQUES FICAM DE FORA desde a separação banco/caixa. Eles agora
        entram no card "Saldo em caixa" — cheque em carteira é dinheiro
        na gaveta. Contá-los também aqui os somava DUAS VEZES no "Total
        disponível": R$ 20 mil onde havia R$ 10.025.

        A conta padrão de cada diário é EXCLUÍDA: ela é o destino
        final, não trânsito. Somá-la duplicaria o saldo.
        """
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(l.balance), 0.0)
              FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id
              JOIN account_account a ON a.id = l.account_id
             WHERE m.state = 'posted'
               AND l.company_id = ANY(%s)
               AND a.account_type <> 'asset_cash'
               -- Cheques fora: já contam no saldo em caixa.
               AND NOT (a.id = ANY(%s))
               AND a.id IN (
                     SELECT DISTINCT pml.payment_account_id
                       FROM account_payment_method_line pml
                       JOIN account_journal j ON j.id = pml.journal_id
                      WHERE pml.payment_account_id IS NOT NULL
                        AND j.company_id = ANY(%s)
                   )
               AND a.id NOT IN (
                     SELECT DISTINCT j.default_account_id
                       FROM account_journal j
                      WHERE j.default_account_id IS NOT NULL
                        AND j.company_id = ANY(%s)
                   )
            """,
            # ORDEM DOS PARÂMETROS, e ela importa:
            #   1º %s  empresas   (l.company_id)
            #   2º %s  CHEQUES    (a.id NOT IN)
            #   3º %s  empresas   (subquery de payment_method_line)
            #   4º %s  empresas   (subquery de journal)
            #
            # Estava `empresas, empresas, empresas, cheques` — o segundo
            # marcador recebia empresas, a exclusão comparava id de
            # conta com id de empresa e nunca casava. Os cheques
            # continuavam contados duas vezes, e o teste mostrou:
            # trânsito 10.000 onde deveria ser zero.
            (empresas, self._gz_contas_cheque(empresas),
             empresas, empresas),
        )
        return round(float(self.env.cr.fetchone()[0] or 0), 2)

    def _gz_em_aberto(self, empresas):
        self.env.cr.execute(
            """
            SELECT a.account_type,
                   COALESCE(SUM(ABS(l.amount_residual)), 0.0)
              FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id
              JOIN account_account a ON a.id = l.account_id
             WHERE m.state = 'posted'
               AND l.company_id = ANY(%s)
               AND l.reconciled IS NOT TRUE
               AND l.amount_residual <> 0
               AND a.account_type IN ('asset_receivable', 'liability_payable')
             GROUP BY 1
            """,
            (empresas,),
        )
        totais = dict(self.env.cr.fetchall())
        return (round(float(totais.get("asset_receivable", 0)), 2),
                round(float(totais.get("liability_payable", 0)), 2))

    # ------------------------------------------------------------------
    # 3. Aging
    # ------------------------------------------------------------------
    def _gz_aging(self, empresas, hoje):
        """Recebíveis e pagáveis que AINDA NÃO venceram, por prazo.

        Só o futuro. O que já venceu tem cards próprios, com nome e dias
        de atraso — porque a ação é diferente: aqui se planeja caixa, lá
        se liga para cobrar.
        """
        self.env.cr.execute(
            """
            SELECT a.account_type,
                   (%s::date - COALESCE(l.date_maturity, l.date)) AS dias,
                   COALESCE(SUM(ABS(l.amount_residual)), 0.0) AS total,
                   COUNT(*) AS quantidade
              FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id
              JOIN account_account a ON a.id = l.account_id
             WHERE m.state = 'posted'
               AND l.company_id = ANY(%s)
               AND l.reconciled IS NOT TRUE
               AND l.amount_residual <> 0
               AND a.account_type IN ('asset_receivable', 'liability_payable')
               AND COALESCE(l.date_maturity, l.date) >= %s
             GROUP BY 1, 2
            """,
            (hoje, empresas, hoje),
        )

        resultado = {
            "receber": {c: {"valor": 0.0, "quantidade": 0}
                        for c, _r, _i, _f in FAIXAS},
            "pagar": {c: {"valor": 0.0, "quantidade": 0}
                      for c, _r, _i, _f in FAIXAS},
        }
        for tipo, dias, total, quantidade in self.env.cr.fetchall():
            lado = ("receber" if tipo == "asset_receivable" else "pagar")
            faixa = self._gz_faixa(dias or 0)
            resultado[lado][faixa]["valor"] += float(total or 0)
            resultado[lado][faixa]["quantidade"] += int(quantidade or 0)

        def montar(lado):
            return [{
                "codigo": codigo,
                "rotulo": rotulo,
                "valor": round(resultado[lado][codigo]["valor"], 2),
                "quantidade": resultado[lado][codigo]["quantidade"],
                # Nada aqui está vencido: a consulta filtra por
                # vencimento >= hoje.
                "vencido": False,
            } for codigo, rotulo, _i, _f in FAIXAS]

        return {
            "receber": montar("receber"),
            "pagar": montar("pagar"),
        }

    def _gz_faixa(self, dias):
        """Classifica pelo que FALTA para vencer.

        A consulta devolve (hoje - vencimento), então futuro vem negativo.
        Invertemos para trabalhar com "dias até vencer", que é como o
        operador pensa.
        """
        falta = -int(dias or 0)
        for codigo, _rotulo, inicio, fim in FAIXAS:
            if falta < (inicio or 0):
                continue
            if fim is None or falta <= fim:
                return codigo
        return "d60_mais"

    # ------------------------------------------------------------------
    # 3b. Vencidos — quem, quanto, há quanto tempo
    # ------------------------------------------------------------------
    def _gz_somar_residual(self, AML, dominio):
        """Soma `amount_residual`, tentando as três APIs em ordem.

        `formatted_read_group` é a da v19; `_read_group` é a reserva; e
        `read_group` fica por último porque emite DeprecationWarning a
        cada chamada e vai sumir.

        Devolve valor ABSOLUTO: a pergunta do painel é "quanto há em
        aberto", e recebível soma positivo enquanto pagável soma
        negativo.
        """
        for nome in ("formatted_read_group", "_read_group", "read_group"):
            metodo = getattr(AML, nome, None)
            if not metodo:
                continue
            try:
                if nome == "read_group":
                    resultado = metodo(dominio, ["amount_residual:sum"], [])
                    bruto = (resultado[0].get("amount_residual")
                             if resultado else 0)
                else:
                    resultado = metodo(dominio, [], ["amount_residual:sum"])
                    bruto = resultado[0][0] if resultado else 0
                if nome != "formatted_read_group":
                    _logger.info(
                        "Painel: agrupamento respondido por `%s` — a API "
                        "preferida da v19 é `formatted_read_group`.", nome)
                return abs(float(bruto or 0))
            except Exception:  # noqa: BLE001
                continue
        _logger.warning(
            "Painel: nenhuma API de agrupamento respondeu; somando em "
            "Python, que é mais caro mas devolve o número certo.")
        return abs(float(sum(AML.search(dominio).mapped("amount_residual"))))

    def _gz_vencidos(self, empresas, hoje, limite=8):
        """Títulos já vencidos, com nome e dias de atraso.

        Lista, não barra. Barra responde "quanto"; cobrança se faz por
        nome, e é o nome que o operador precisa para agir.

        A ordenação é DIFERENTE entre os dois lados, e é deliberado:

        **A receber** vai do mais antigo primeiro. Quanto mais velho o
        título, menor a chance de receber — e é ele que precisa de
        atenção antes de virar perda.

        **A pagar** vai do maior valor primeiro. Aqui a pergunta é outra:
        o que mais dói no caixa se continuar em aberto, e o que
        provavelmente já está gerando juros.
        """
        AML = self.env["account.move.line"].sudo()
        base = [
            ("company_id", "in", empresas),
            ("parent_state", "=", "posted"),
            ("reconciled", "=", False),
            ("amount_residual", "!=", 0),
            ("date_maturity", "<", hoje),
        ]

        def montar(tipo, ordem, receber):
            # SINAL do residual separa título de CRÉDITO NÃO APLICADO.
            #
            # Nota de crédito de cliente tem `amount_residual` NEGATIVO
            # numa conta a receber. Sem este filtro ela entrava na lista
            # de "vencidos a receber" — e, pior, SUBTRAÍA do total: o
            # painel mostrava menos vencido do que havia, e a diferença
            # era plausível demais para alguém desconfiar.
            #
            # Recebível soma positivo; pagável soma negativo. O que
            # inverte o sinal esperado é crédito a aplicar, e isso é
            # outra pergunta — merece bloco próprio, não a lista de
            # cobrança.
            sinal = [("amount_residual", ">", 0)] if receber \
                else [("amount_residual", "<", 0)]
            titulos = AML.search(
                base + sinal + [("account_id.account_type", "=", tipo)],
                order=ordem, limit=limite)
            # A API de agrupamento MUDOU entre versões:
            # `read_group` → `_read_group` → `formatted_read_group`. O
            # primeiro ainda responde na v19, com aviso de depreciação a
            # cada chamada, e some numa versão futura.
            #
            # Tenta em ordem de preferência e DECLARA qual respondeu no
            # log: quando o número surpreender, dá para saber o caminho
            # sem abrir código — que é a razão de a casa fazer assim.
            dominio_total = base + sinal + [
                ("account_id.account_type", "=", tipo)]
            soma = self._gz_somar_residual(AML, dominio_total)
            quantidade = AML.search_count(dominio_total)

            itens = []
            for titulo in titulos:
                vencimento = titulo.date_maturity
                dias = (hoje - vencimento).days if vencimento else 0
                itens.append({
                    "move_id": titulo.move_id.id,
                    "documento": titulo.move_id.name or "",
                    "parceiro": (titulo.partner_id.display_name
                                 or _("(sem parceiro)")),
                    "vencimento": (vencimento.strftime("%d/%m/%Y")
                                   if vencimento else ""),
                    "dias": dias,
                    # Faixa para a cor do badge. Acima de 90 dias a
                    # probabilidade de recebimento cai muito, e o vermelho
                    # forte comunica isso sem precisar de legenda.
                    "gravidade": ("critico" if dias > 90
                                  else "alto" if dias > 30
                                  else "medio"),
                    "valor": round(abs(float(titulo.amount_residual)), 2),
                })
            return {
                "itens": itens,
                "total": round(soma, 2),
                "quantidade": quantidade,
                "receber": receber,
            }

        return {
            # Mais antigo primeiro: o que está prestes a virar perda.
            "receber": montar(
                "asset_receivable", "date_maturity asc, id", True),
            # Maior valor primeiro. O "asc" não é engano: em conta a
            # pagar o amount_residual é NEGATIVO, então ascendente traz o
            # maior valor absoluto na frente.
            "pagar": montar(
                "liability_payable", "amount_residual asc, date_maturity", False),
        }

    # ------------------------------------------------------------------
    # 4. Despesas por conta
    # ------------------------------------------------------------------
    def _gz_despesas_por_conta(self, empresas, hoje, limite=6):
        """Para onde o dinheiro foi no mês, por conta contábil.

        Um efeito colateral útil: fatia grande numa conta que não faz
        sentido para o negócio — custo de produção numa empresa de
        serviços — salta aos olhos aqui antes de aparecer em qualquer
        relatório.
        """
        inicio = hoje.replace(day=1)
        self.env.cr.execute(
            """
            SELECT l.account_id,
                   COALESCE(SUM(l.balance), 0.0) AS total
              FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id
              JOIN account_account a ON a.id = l.account_id
             WHERE m.state = 'posted'
               AND l.company_id = ANY(%s)
               AND l.date >= %s
               AND l.date <= %s
               AND a.account_type IN ('expense', 'expense_depreciation',
                                      'expense_direct_cost')
             GROUP BY 1
             HAVING SUM(l.balance) > 0
             ORDER BY 2 DESC
            """,
            # Limite superior: sem ele a consulta pegava TUDO a partir do
            # dia 1, inclusive lançamento com data futura — que existe
            # (provisão, fatura pós-datada) e inflava "o mês". A suíte
            # expôs isso ao consultar um mês de 2001 e receber 5,00 de
            # movimento de hoje.
            (empresas, inicio, hoje),
        )
        linhas = self.env.cr.fetchall()
        if not linhas:
            return {"total": 0.0, "itens": []}

        Conta = self.env["account.account"].sudo()
        itens, outros = [], 0.0
        for posicao, (conta_id, total) in enumerate(linhas):
            valor = round(float(total or 0), 2)
            if posicao < limite:
                conta = Conta.browse(conta_id)
                itens.append({
                    "account_id": conta_id,
                    "conta": conta.name or "?",
                    "codigo": conta.code or "",
                    "valor": valor,
                })
            else:
                outros += valor
        if outros:
            itens.append({
                "account_id": False,
                "conta": _("Demais contas"),
                "codigo": "",
                "valor": round(outros, 2),
            })

        total = round(sum(i["valor"] for i in itens), 2)
        for item in itens:
            item["percentual"] = (
                round(item["valor"] / total * 100.0, 1) if total else 0.0)
        return {"total": total, "itens": itens}

    # ------------------------------------------------------------------
    # 5. Vencendo — o bloco mais acionável
    # ------------------------------------------------------------------
    def _gz_vencendo(self, empresas, hoje, limite=8):
        """O que vence hoje e nesta semana.

        Não estava no painel de referência, e é o que faz alguém agir
        hoje. Indicador mostra situação; isto mostra tarefa.
        """
        fim_semana = hoje + timedelta(days=7)
        AML = self.env["account.move.line"].sudo()
        titulos = AML.search([
            ("company_id", "in", empresas),
            ("parent_state", "=", "posted"),
            ("reconciled", "=", False),
            ("amount_residual", "!=", 0),
            ("account_id.account_type", "in",
             ("asset_receivable", "liability_payable")),
            ("date_maturity", "<=", fim_semana),
        ], order="date_maturity, id", limit=limite * 3)

        itens = []
        for titulo in titulos[:limite]:
            vencimento = titulo.date_maturity
            entrada = (titulo.account_id.account_type == "asset_receivable")
            itens.append({
                "move_id": titulo.move_id.id,
                "documento": titulo.move_id.name or "",
                "parceiro": titulo.partner_id.display_name or _("(sem parceiro)"),
                "vencimento": (vencimento.strftime("%d/%m")
                               if vencimento else ""),
                "dias": (vencimento - hoje).days if vencimento else 0,
                "valor": round(abs(float(titulo.amount_residual)), 2),
                "entrada": entrada,
                "vencido": bool(vencimento and vencimento < hoje),
            })
        return {
            "itens": itens,
            "total": len(titulos),
            "valor_semana": round(sum(
                abs(float(t.amount_residual)) for t in titulos), 2),
        }

    # ------------------------------------------------------------------
    # 6. Últimos lançamentos
    # ------------------------------------------------------------------
    def _gz_ultimos_lancamentos(self, empresas, limite=8):
        Move = self.env["account.move"].sudo()
        movimentos = Move.search([
            ("company_id", "in", empresas),
            ("state", "=", "posted"),
            ("move_type", "in", ("out_invoice", "in_invoice",
                                 "out_refund", "in_refund")),
        ], order="invoice_date desc, id desc", limit=limite)

        return [{
            "move_id": m.id,
            "documento": m.name or "",
            "parceiro": m.partner_id.display_name or "",
            "data": (m.invoice_date.strftime("%d/%m")
                     if m.invoice_date else ""),
            "valor": round(abs(float(m.amount_total)), 2),
            "entrada": m.move_type in ("out_invoice", "in_refund"),
            "pago": m.payment_state in ("paid", "reversed"),
        } for m in movimentos]

    # ------------------------------------------------------------------
    # 7. Pendências — o que exige ação
    # ------------------------------------------------------------------
    def _gz_pendencias(self, empresas, hoje):
        """Contadores dos atalhos, para o operador saber onde há trabalho.

        Botão com número diz mais que botão sem: "Conciliar (12)" leva
        alguém a clicar; "Conciliar" é só um botão.
        """
        pendencias = {}

        StLine = self.env["account.bank.statement.line"].sudo()
        pendencias["extrato"] = StLine.search_count([
            ("company_id", "in", empresas),
            ("is_reconciled", "=", False),
        ])

        Move = self.env["account.move"].sudo()
        pendencias["rascunhos"] = Move.search_count([
            ("company_id", "in", empresas),
            ("state", "=", "draft"),
            ("move_type", "in", ("out_invoice", "in_invoice")),
        ])

        # NF-e a lançar: só existe com o gz_importacao_mcp_notas. Mesmo
        # padrão plugável das verificações do fechamento.
        Recebida = self.env.get("gz.nfe.recebida")
        if Recebida is not None:
            pendencias["nfe"] = Recebida.sudo().search_count([
                ("company_id", "in", empresas),
                ("estado_lancamento", "=", "pendente"),
                ("aproveitavel", "=", True),
            ])
            pendencias["nfe_cancelada"] = Recebida.sudo().search_count([
                ("company_id", "in", empresas),
                ("cancelada_apos_lancamento", "=", True),
            ])
        return pendencias
