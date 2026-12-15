# -*- coding: utf-8 -*-
import logging
from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models, tools

_logger = logging.getLogger(__name__)


class GzFluxoProjetadoReport(models.Model):
    """SQL view sobre account.move.line com o recorte de contas a receber/pagar.

    Nao ha tabela fisica: _auto = False + CREATE VIEW no init(). Isso mantem o
    dado sempre atualizado e ainda permite usar dominios ORM normais (e portanto
    as regras de multiempresa) por cima.
    """

    _name = "gz.fluxo.projetado.report"
    _description = "Fluxo de Caixa Projetado - Analise"
    _auto = False
    _order = "data_vencimento"
    _rec_name = "documento"

    data_vencimento = fields.Date(string="Vencimento", readonly=True)
    company_id = fields.Many2one("res.company", string="Empresa", readonly=True)
    partner_id = fields.Many2one("res.partner", string="Parceiro", readonly=True)
    move_id = fields.Many2one("account.move", string="Lancamento", readonly=True)
    journal_id = fields.Many2one("account.journal", string="Diario", readonly=True)
    documento = fields.Char(string="Documento", readonly=True)
    tipo = fields.Selection(
        [("entrada", "Entrada"), ("saida", "Saida")], string="Tipo", readonly=True
    )
    situacao = fields.Selection(
        [("realizado", "Realizado"), ("previsto", "Previsto")],
        string="Situacao",
        readonly=True,
    )
    valor_total = fields.Monetary(string="Valor do titulo", readonly=True)
    valor_aberto = fields.Monetary(string="Valor em aberto", readonly=True)
    currency_id = fields.Many2one("res.currency", string="Moeda", readonly=True)

    # ------------------------------------------------------------------
    # SQL view
    # ------------------------------------------------------------------
    def _query(self):
        return """
            SELECT
                aml.id                                  AS id,
                aml.date_maturity                       AS data_vencimento,
                am.company_id                           AS company_id,
                aml.partner_id                          AS partner_id,
                aml.move_id                             AS move_id,
                am.journal_id                           AS journal_id,
                am.name                                 AS documento,
                CASE
                    WHEN aa.account_type = 'asset_receivable' THEN 'entrada'
                    ELSE 'saida'
                END                                     AS tipo,
                CASE
                    WHEN aml.amount_residual = 0 THEN 'realizado'
                    ELSE 'previsto'
                END                                     AS situacao,
                ABS(aml.balance)                        AS valor_total,
                ABS(aml.amount_residual)                AS valor_aberto,
                rc.currency_id                          AS currency_id
            FROM account_move_line aml
            JOIN account_move    am ON am.id = aml.move_id
            JOIN account_account aa ON aa.id = aml.account_id
            JOIN res_company     rc ON rc.id = am.company_id
            WHERE am.state = 'posted'
              AND aml.date_maturity IS NOT NULL
              AND aa.account_type IN ('asset_receivable', 'liability_payable')
        """

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(
            "CREATE OR REPLACE VIEW %s AS (%s)" % (self._table, self._query())
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _empresas(self):
        return self.env.companies.ids or [self.env.company.id]

    def _saldo_em_caixa(self):
        """Soma dos saldos das contas de banco e caixa (account_type asset_cash).

        Usa _read_group com fallback: a assinatura mudou entre versoes e um
        dashboard nao pode quebrar inteiro por causa disso.
        """
        dominio = [
            ("account_id.account_type", "=", "asset_cash"),
            ("parent_state", "=", "posted"),
            ("company_id", "in", self._empresas()),
        ]
        Linha = self.env["account.move.line"]
        try:
            resultado = Linha._read_group(dominio, [], ["balance:sum"])
            return resultado[0][0] or 0.0 if resultado else 0.0
        except Exception:  # pragma: no cover
            _logger.warning(
                "Fallback do saldo em caixa: _read_group indisponivel", exc_info=True
            )
            return sum(Linha.search(dominio).mapped("balance"))

    def _gz_pagamentos_em_transito(self, empresas, fim_periodo):
        """Pagamentos registrados que o extrato ainda não confirmou.

        Devolve no MESMO formato dos títulos, para cair nos mesmos baldes
        sem código de exceção — para o caixa não há diferença entre "vai
        vencer" e "já saiu do título e ainda não chegou ao banco".

        **Posicionamento pela data em que o dinheiro muda de mãos:**
        `effective_date` quando existe (cheque pré-datado bom para o dia
        30 é entrada do dia 30, não do dia em que foi recebido) e `date`
        no resto. É o mesmo critério que o `mcp_gestao` já aplicava só a
        cheques.

        `state = 'in_process'` é o estado do Odoo 19 para pagamento
        postado e não conciliado — o mesmo que o bloco "Pagamentos
        aguardando conciliação" do painel de pendências usa. Conferido
        contra `gz_pendencias._gz_pagamentos_nao_conciliados` antes de
        escrever, em vez de suposto.
        """
        Payment = self.env.get("account.payment")
        if Payment is None:
            # Base sem `account_payment` — plugabilidade, não descuido.
            return []

        pagamentos = Payment.sudo().search([
            ("company_id", "in", empresas),
            ("state", "=", "in_process"),
        ])
        linhas = []
        for pagamento in pagamentos:
            data = pagamento.effective_date if (
                "effective_date" in pagamento._fields
                and pagamento.effective_date) else pagamento.date
            if not data or data > fim_periodo:
                continue
            # `payment_type` diz o sentido: `inbound` é dinheiro que
            # entra. Derivar do sinal do valor daria errado em estorno.
            entrada = pagamento.payment_type == "inbound"
            linhas.append({
                "data_vencimento": data,
                "tipo": "entrada" if entrada else "saida",
                "valor_aberto": abs(float(pagamento.amount or 0.0)),
                "valor_total": abs(float(pagamento.amount or 0.0)),
                "partner_id": (pagamento.partner_id.id,
                               pagamento.partner_id.display_name)
                if pagamento.partner_id else False,
                "move_id": False,
                "documento": pagamento.name or "",
                "gz_em_transito": True,
            })
        if linhas:
            _logger.info(
                "Fluxo projetado: %s pagamento(s) em trânsito somados à "
                "projeção — não estavam nem na carteira nem no saldo.",
                len(linhas))
        return linhas

    def _rotulo_semana(self, inicio, fim):
        return "%s - %s" % (inicio.strftime("%d/%m"), fim.strftime("%d/%m"))

    # ------------------------------------------------------------------
    # Ponto minimo e runway
    # ------------------------------------------------------------------
    @api.model
    def _gz_ponto_minimo(self, projecao, saldo_atual, hoje):
        """Menor saldo do periodo, a data em que ocorre e o runway.

        ``runway_dias`` conta ate o PRIMEIRO dia com saldo negativo, nao
        ate o ponto minimo: o que interessa e quando o dinheiro acaba, e
        depois disso a curva pode subir de novo sem que o problema tenha
        deixado de existir.

        Devolve ``runway_dias = None`` quando o saldo nao fica negativo no
        horizonte. Colocar o numero de dias do periodo ali seria mentir por
        omissao — "60 dias de folego" quando na verdade nao se olhou alem.
        """
        if not projecao:
            return {
                "valor": saldo_atual,
                "data": False,
                "dias_ate": 0,
                "negativo": saldo_atual < 0,
                "runway_dias": None,
                "runway_data": False,
            }

        minimo = min(projecao, key=lambda p: p["saldo"])
        data_minimo = fields.Date.to_date(minimo["data"])

        primeiro_negativo = next(
            (p for p in projecao if p["saldo"] < 0), None)
        runway_data = (fields.Date.to_date(primeiro_negativo["data"])
                       if primeiro_negativo else False)

        return {
            "valor": minimo["saldo"],
            "data": data_minimo.strftime("%d/%m/%Y"),
            "dias_ate": (data_minimo - hoje).days,
            "negativo": minimo["saldo"] < 0,
            "runway_dias": ((runway_data - hoje).days
                            if runway_data else None),
            "runway_data": (runway_data.strftime("%d/%m/%Y")
                            if runway_data else False),
        }

    # ------------------------------------------------------------------
    # Prontidao dos dados
    # ------------------------------------------------------------------
    @api.model
    def _gz_prontidao(self, empresas, hoje, fim_periodo):
        """Verifica se os dados sustentam a projecao.

        Cada item devolve codigo, titulo, quantidade, valor e um dominio
        para o painel abrir a lista. Sem o dominio, o operador saberia que
        ha 12 titulos sem vencimento e nao teria como chegar neles.

        A lista e deliberadamente curta. Verificacao que dispara sempre
        vira ruido, e ruido faz o operador ignorar tambem as que importam.
        """
        Move = self.env["account.move"].sudo()
        Linha = self.env["account.move.line"].sudo()
        itens = []

        # 1. Titulo postado sem vencimento.
        #
        # Nao entra na projecao e nao aparece em lugar nenhum — some em
        # silencio. E o motivo de esta verificacao ser a primeira.
        dominio_sem_venc = [
            ("company_id", "in", empresas),
            ("parent_state", "=", "posted"),
            ("account_id.account_type", "in",
             ("asset_receivable", "liability_payable")),
            ("reconciled", "=", False),
            ("amount_residual", "!=", 0),
            ("date_maturity", "=", False),
        ]
        sem_vencimento = Linha.search(dominio_sem_venc)
        if sem_vencimento:
            itens.append({
                "codigo": "sem_vencimento",
                "titulo": _("%s título(s) sem data de vencimento")
                % len(sem_vencimento),
                "detalhe": _(
                    "Não entram na projeção. O valor abaixo está fora de "
                    "todos os números desta tela."),
                "quantidade": len(sem_vencimento),
                "valor": sum(
                    abs(l.amount_residual) for l in sem_vencimento),
                "gravidade": "alta",
                "model": "account.move.line",
                "domain": dominio_sem_venc,
            })

        # 2. Fatura em rascunho antiga.
        #
        # Vai virar titulo e ainda nao esta projetada. Sete dias e o corte
        # que separa "acabou de ser criada" de "esqueceram".
        limite_rascunho = hoje - timedelta(days=7)
        dominio_rascunho = [
            ("company_id", "in", empresas),
            ("state", "=", "draft"),
            ("move_type", "in",
             ("out_invoice", "in_invoice", "out_refund", "in_refund")),
            ("invoice_date", "<=", limite_rascunho),
        ]
        rascunhos = Move.search(dominio_rascunho)
        if rascunhos:
            itens.append({
                "codigo": "rascunho_antigo",
                "titulo": _("%s fatura(s) em rascunho há mais de 7 dias")
                % len(rascunhos),
                "detalhe": _(
                    "Ainda não geraram título e por isso não estão "
                    "projetadas."),
                "quantidade": len(rascunhos),
                "valor": sum(abs(m.amount_total) for m in rascunhos),
                "gravidade": "media",
                "model": "account.move",
                "domain": dominio_rascunho,
            })

        # 3. Nota cancelada depois de lancada.
        #
        # A fatura continua projetando uma saida que nao existe mais. Esta
        # verificacao so aparece com o gz_importacao_mcp_notas instalado —
        # mesmo padrao das verificacoes plugaveis do fechamento.
        Recebida = self.env.get("gz.nfe.recebida")
        if Recebida is not None:
            dominio_cancelada = [
                ("company_id", "in", empresas),
                ("cancelada_apos_lancamento", "=", True),
            ]
            canceladas = Recebida.sudo().search(dominio_cancelada)
            if canceladas:
                itens.append({
                    "codigo": "cancelada_apos_lancamento",
                    "titulo": _("%s nota(s) cancelada(s) depois de lançada(s)")
                    % len(canceladas),
                    "detalhe": _(
                        "A fatura projeta uma saída de um documento que "
                        "não existe mais na Receita."),
                    "quantidade": len(canceladas),
                    "valor": sum(n.valor_total for n in canceladas),
                    "gravidade": "alta",
                    "model": "gz.nfe.recebida",
                    "domain": dominio_cancelada,
                })

        # 4. Contrato suspenso sem prazo de retorno.
        #
        # A projecao o exclui de proposito (nao se projeta o que nao tem
        # data de voltar) — mas exclusao silenciosa e o mesmo defeito do
        # titulo sem vencimento: o numero parece completo e nao esta. O
        # item existe para a ausencia ser visivel. Plugavel: sem o
        # base_accounting_kit nao ha contratos e o item nao aparece.
        Contrato = self.env.get("account.recurring.invoice")
        if Contrato is not None and "gz_suspenso" in Contrato._fields:
            dominio_suspenso = [
                ("company_id", "in", empresas),
                ("state", "=", "running"),
                ("gz_suspenso", "=", True),
                ("gz_suspenso_ate", "=", False),
            ]
            suspensos = Contrato.sudo().search(dominio_suspenso)
            if suspensos:
                itens.append({
                    "codigo": "contrato_suspenso_sem_prazo",
                    "titulo": _("%s contrato(s) suspenso(s) sem prazo")
                    % len(suspensos),
                    "detalhe": _(
                        "Fora da projeção até ganharem data de retorno. "
                        "A receita abaixo não está em nenhum número desta "
                        "tela."),
                    "quantidade": len(suspensos),
                    "valor": sum(
                        sum(l.quantity * l.price_unit for l in c.line_ids)
                        for c in suspensos),
                    "gravidade": "media",
                    "model": "account.recurring.invoice",
                    "domain": dominio_suspenso,
                })

        # Diário de banco SEM conta pendente configurada.
        #
        # **Por que isto é prontidão e não configuração.** A projeção
        # soma o dinheiro EM TRÂNSITO — pagamento registrado e ainda não
        # conciliado. Esse estado (`in_process`) só existe quando o
        # diário tem conta pendente: sem ela, o Odoo concilia na hora, o
        # dinheiro vai direto para o saldo, e a perna de trânsito fica
        # vazia.
        #
        # Isso não está ERRADO — a projeção continua certa, porque o
        # valor já entrou no saldo. Mas muda o que os números
        # significam, e o operador que vê "0 em trânsito" precisa saber
        # se é porque não há nada em trânsito ou porque o diário não
        # separa as duas coisas.
        #
        # Era uma das perguntas que a auditoria de 29/08/2026 mandava
        # fazer ao banco à mão. Perguntar à mão depende de alguém
        # lembrar; aqui a resposta aparece na tela de quem opera.
        Diario = self.env["account.journal"].sudo()
        campo_pendente = ("outstanding_account_id"
                          if "outstanding_account_id" in Diario._fields
                          else None)
        if campo_pendente:
            dominio_sem_pendente = [
                ("company_id", "in", empresas),
                ("type", "in", ("bank", "cash")),
                (campo_pendente, "=", False),
            ]
            sem_pendente = Diario.search(dominio_sem_pendente)
            if sem_pendente:
                itens.append({
                    "codigo": "diario_sem_conta_pendente",
                    "titulo": _("%s diário(s) sem conta pendente")
                    % len(sem_pendente),
                    "detalhe": _(
                        "Nestes diários o pagamento é conciliado na hora, "
                        "e não existe 'dinheiro em trânsito' a projetar. "
                        "Não é erro — mas explica um total de trânsito "
                        "zerado, e vale conferir se é o desejado."),
                    "quantidade": len(sem_pendente),
                    "valor": 0.0,
                    "gravidade": "baixa",
                    "model": "account.journal",
                    "domain": dominio_sem_pendente,
                })

        return {
            "itens": itens,
            "tem_alta": any(i["gravidade"] == "alta" for i in itens),
            "total": len(itens),
        }

    # ------------------------------------------------------------------
    # Receita e despesa contratadas (faturamento recorrente)
    # ------------------------------------------------------------------
    @api.model
    def _gz_ocorrencias_recorrentes(self, hoje, fim_periodo, empresas):
        """Parcelas futuras dos contratos recorrentes ativos no horizonte.

        O furo que isto fecha: a projecao enxergava apenas titulos JA
        LANCADOS. Num negocio de contratos, a parte mais previsivel do
        caixa — a receita contratada dos proximos 60 dias — estava
        invisivel, e o ponto minimo era calculado sem ela. A projecao
        parecia pior do que a realidade, o que e o erro menos perigoso,
        mas ainda e erro: decisao de antecipar recebivel ou segurar
        pagamento tomada sobre numero errado.

        Sem duplicar com os titulos: ``date_next`` e, por definicao, a
        proxima data AINDA NAO GERADA — tudo dali em diante nao existe
        como fatura. O que ja virou fatura entra pela view SQL como
        sempre entrou.

        Plugavel, nao dependente: ``env.get()`` devolve None sem o
        base_accounting_kit instalado e a projecao segue so com titulos
        — mesmo padrao da verificacao de nota cancelada na prontidao.
        Este modulo continua dependendo apenas de account e web.

        Limitacoes assumidas (documentadas para nao virarem surpresa):
        - valor = quantidade x preco das linhas, sem calcular impostos.
          Para NFS-e de servico o ISS costuma estar embutido no preco,
          entao a aproximacao e boa; se um dia houver contrato com
          imposto por fora relevante, revisar aqui.
        - vencimento = data da geracao. A condicao de pagamento do
          cliente pode empurrar o vencimento real alguns dias; para
          projecao semanal a diferenca raramente muda o balde.
        """
        Contrato = self.env.get("account.recurring.invoice")
        if Contrato is None:
            return []

        contratos = Contrato.sudo().search([
            ("state", "=", "running"),
            ("date_next", "!=", False),
            ("date_next", "<=", fim_periodo),
            ("company_id", "in", empresas),
        ])

        ocorrencias = []
        for contrato in contratos:
            # Suspensao sem prazo: nao se projeta o que nao tem data de
            # voltar. O contrato aparece na prontidao (abaixo) em vez de
            # inflar a projecao com uma receita que talvez nao venha.
            suspenso = getattr(contrato, "gz_suspenso", False)
            suspenso_ate = getattr(contrato, "gz_suspenso_ate", False)
            if suspenso and not suspenso_ate:
                continue

            valor = sum(l.quantity * l.price_unit for l in contrato.line_ids)
            if not valor:
                continue
            tipo = ("saida" if contrato.move_type in ("in_invoice", "in_refund")
                    else "entrada")

            data = contrato.date_next
            # Teto de iteracoes espelhando o _generate_due do kit: um
            # date_next mal configurado nao pode virar laco infinito.
            for _iteracao in range(500):
                if not data or data > fim_periodo:
                    break
                if contrato.date_end and data > contrato.date_end:
                    break
                # Ocorrencia dentro da janela de suspensao com prazo:
                # pula a parcela, o contrato retoma depois.
                if not (suspenso and suspenso_ate and data <= suspenso_ate):
                    ocorrencias.append({
                        "data_vencimento": max(data, hoje),
                        "tipo": tipo,
                        "valor_aberto": valor,
                        "documento": _("Contrato %s") % (contrato.name or ""),
                        "partner_id": (contrato.partner_id.id,
                                       contrato.partner_id.display_name),
                        "move_id": False,
                        "recorrente": True,
                    })
                data = contrato._next_date(data)

        return ocorrencias

    # ------------------------------------------------------------------
    # API do dashboard
    # ------------------------------------------------------------------
    @api.model
    def _gz_por_categoria(self, titulos):
        """Títulos em aberto agrupados pela sigla do catálogo.

        A categoria de um título é a da linha de natureza DOMINANTE do
        documento — produto primeiro, conta depois, "Não classificado"
        por último —, pelo mesmo classificador da DRE gerencial. Nunca
        some: o que não se classifica aparece como tal.

        Em Python, não no SQL da view: a view nasce na instalação, e a
        ordem de criação das colunas não garante que a sigla da conta já
        exista naquele momento — seria erro intermitente em servidor
        limpo.
        """
        Motor = self.env["gz.relatorio.gerencial"]
        from .gz_relatorio_gerencial import ESTRUTURA_DRE
        rotulos = {k: r for k, r, _t in ESTRUTURA_DRE}
        rotulos.update({"TRIB": "Tributos e obrigações", "SOC": "Sócio",
                        "MUT": "Mútuos", "FINAN": "Financiamentos",
                        "INV": "Investimentos", "TRF": "Transferências",
                        "NC": "Não classificado"})
        ids_mov = {t["move_id"][0] for t in titulos if t.get("move_id")}
        movs = self.env["account.move"].sudo().browse(list(ids_mov))
        cache, sigla_mov = {}, {}
        for m in movs:
            nat = m.line_ids.filtered(lambda l: l.account_id.account_type
                                      not in ("asset_receivable",
                                              "liability_payable"))
            dom = max(nat, key=lambda l: abs(l.balance), default=None)
            sigla_mov[m.id] = (Motor._classificar_linha(dom, cache)[0]
                               if dom else "NC")
        grupos = {}
        for t in titulos:
            s = sigla_mov.get(t["move_id"][0] if t.get("move_id") else 0,
                              "NC")
            g = grupos.setdefault(s, {"sigla": s, "entradas": 0.0,
                                      "saidas": 0.0, "qtd": 0})
            g["entradas" if t["tipo"] == "entrada" else "saidas"] += \
                t["valor_aberto"] or 0.0
            g["qtd"] += 1
        out = []
        for g in grupos.values():
            rot = rotulos.get(g["sigla"], g["sigla"])
            g["rotulo"] = "[%s] %s" % (g["sigla"], rot.lstrip("(−)±= ").strip())
            out.append(g)
        return sorted(out, key=lambda g: -(g["entradas"] + g["saidas"]))

    def get_dashboard_data(self, dias=60):
        dias = int(dias) if dias in (30, 60, 90) else 60
        hoje = fields.Date.context_today(self)
        fim_periodo = hoje + timedelta(days=dias)
        empresas = self._empresas()
        moeda = self.env.company.currency_id

        # -- titulos em aberto: vencidos ate hoje + a vencer dentro do periodo
        titulos = self.search_read(
            [
                ("company_id", "in", empresas),
                ("situacao", "=", "previsto"),
                ("data_vencimento", "<=", fim_periodo),
            ],
            ["data_vencimento", "tipo", "valor_aberto", "partner_id", "move_id", "documento"],
        )

        # -- titulos ja liquidados com vencimento dentro do periodo (informativo)
        liquidados = self.search_read(
            [
                ("company_id", "in", empresas),
                ("situacao", "=", "realizado"),
                ("data_vencimento", ">=", hoje),
                ("data_vencimento", "<=", fim_periodo),
            ],
            ["data_vencimento", "tipo", "valor_total"],
        )

        saldo_atual = self._saldo_em_caixa()

        # -- parcelas futuras dos contratos recorrentes: entram nos
        # mesmos baldes e na mesma curva que os titulos, porque para o
        # caixa nao ha diferenca entre "vai vencer" e "vai ser gerado e
        # vencer". A distincao fica nos KPIs, para quem quiser saber
        # quanto da projecao e receita contratada.
        recorrentes = self._gz_ocorrencias_recorrentes(
            hoje, fim_periodo, empresas)
        recorrente_entradas = sum(
            o["valor_aberto"] for o in recorrentes if o["tipo"] == "entrada")
        recorrente_saidas = sum(
            o["valor_aberto"] for o in recorrentes if o["tipo"] == "saida")
        # ── Dinheiro EM TRÂNSITO: a perna que faltava ─────────────────
        #
        # **O buraco, e por que ele era invisível.** Um pagamento
        # registrado e ainda não conciliado cai entre as duas pernas
        # existentes:
        #
        #   * some da CARTEIRA — o título tem `amount_residual = 0`, e a
        #     view só traz `situacao = 'previsto'`;
        #   * some do SALDO — o dinheiro está na conta pendente do
        #     diário, que não é `asset_cash`.
        #
        # Resultado: um PIX de R$ 20.000 recebido ontem e ainda não
        # conciliado simplesmente NÃO APARECE. Quem pergunta "quanto
        # tenho dia 30" recebe menos do que tem, e o número é plausível
        # demais para alguém desconfiar.
        #
        # O `mcp_gestao` já corrigira isso para CHEQUE — filtrando
        # `effective_date != False`, que é o campo do PDC. A correção
        # parou no sintoma: cheque é UM caso de dinheiro em trânsito, não
        # a categoria. Aqui a categoria inteira entra, e o `mcp_gestao`
        # passa a consumir daqui — fonte única, para que o assistente e
        # a tela não respondam números diferentes à mesma pergunta.
        transito = self._gz_pagamentos_em_transito(empresas, fim_periodo)
        titulos = titulos + recorrentes + transito

        # ------------------------------------------------------------------
        # Baldes semanais (segunda a domingo), comecando na semana de hoje
        # ------------------------------------------------------------------
        inicio_semana_1 = hoje - timedelta(days=hoje.weekday())
        qtd_semanas = -(-dias // 7)  # ceil

        semanas = []
        for indice in range(qtd_semanas):
            inicio = inicio_semana_1 + timedelta(weeks=indice)
            semanas.append(
                {
                    "indice": indice + 1,
                    "rotulo": "Semana %d" % (indice + 1),
                    "periodo": self._rotulo_semana(inicio, inicio + timedelta(days=6)),
                    "inicio": inicio,
                    "fim": inicio + timedelta(days=6),
                    "entradas_realizadas": 0.0,
                    "entradas_previstas": 0.0,
                    "saidas_realizadas": 0.0,
                    "saidas_previstas": 0.0,
                }
            )

        def bucket(data):
            """Vencidos caem na semana 1; datas futuras na semana correspondente."""
            if data < inicio_semana_1:
                return 0
            delta = (data - inicio_semana_1).days // 7
            return delta if delta < qtd_semanas else None

        atrasado_receber = atrasado_pagar = 0.0
        for titulo in titulos:
            valor = titulo["valor_aberto"] or 0.0
            data = titulo["data_vencimento"]
            if data < hoje:
                if titulo["tipo"] == "entrada":
                    atrasado_receber += valor
                else:
                    atrasado_pagar += valor
            posicao = bucket(data)
            if posicao is None:
                continue
            chave = "entradas_previstas" if titulo["tipo"] == "entrada" else "saidas_previstas"
            semanas[posicao][chave] += valor

        for titulo in liquidados:
            posicao = bucket(titulo["data_vencimento"])
            if posicao is None:
                continue
            chave = "entradas_realizadas" if titulo["tipo"] == "entrada" else "saidas_realizadas"
            semanas[posicao][chave] += titulo["valor_total"] or 0.0

        # -- encadeia o saldo: so o PREVISTO move a projecao.
        # O que ja foi liquidado ja esta refletido no saldo bancario; somar de
        # novo seria contar duas vezes.
        saldo_corrente = saldo_atual
        for semana in semanas:
            semana["saldo_inicial"] = saldo_corrente
            semana["total_entradas"] = semana["entradas_realizadas"] + semana["entradas_previstas"]
            semana["total_saidas"] = semana["saidas_realizadas"] + semana["saidas_previstas"]
            semana["fluxo_liquido"] = semana["entradas_previstas"] - semana["saidas_previstas"]
            saldo_corrente += semana["fluxo_liquido"]
            semana["saldo_final"] = saldo_corrente
            semana.pop("inicio")
            semana.pop("fim")

        # ------------------------------------------------------------------
        # Curva diaria de projecao
        # ------------------------------------------------------------------
        por_dia = defaultdict(float)
        for titulo in titulos:
            data = max(titulo["data_vencimento"], hoje)
            sinal = 1.0 if titulo["tipo"] == "entrada" else -1.0
            por_dia[data] += sinal * (titulo["valor_aberto"] or 0.0)

        projecao = []
        saldo_corrente = saldo_atual
        dia = hoje
        while dia <= fim_periodo:
            saldo_corrente += por_dia.get(dia, 0.0)
            projecao.append({"data": dia.strftime("%Y-%m-%d"), "saldo": saldo_corrente})
            dia += timedelta(days=1)

        # ------------------------------------------------------------------
        # Ponto minimo de caixa e runway
        #
        # O saldo projetado ao FIM do periodo esconde o que decide a acao.
        # Com 50 mil hoje, 200 mil a receber no dia 28 e 180 mil a pagar no
        # dia 10, o saldo final e confortavel — e no dia 10 o caixa fura.
        #
        # Calculado sobre a curva DIARIA, nao sobre as semanas: o furo
        # acontece num dia, e arredondar para a semana esconderia a data em
        # que ele ocorre — que e justamente o que permite agir.
        # ------------------------------------------------------------------
        ponto_minimo = self._gz_ponto_minimo(projecao, saldo_atual, hoje)

        # ------------------------------------------------------------------
        # Prontidao dos dados
        #
        # A projecao so vale o que valem os dados. Um titulo postado sem
        # vencimento nao entra em lugar nenhum e some em silencio — que e o
        # pior tipo de erro num painel, porque o numero parece completo.
        #
        # Mesmo raciocinio das verificacoes do gz_fechamento, aplicado a
        # projecao.
        # ------------------------------------------------------------------
        prontidao = self._gz_prontidao(empresas, hoje, fim_periodo)

        # ------------------------------------------------------------------
        # Proximos vencimentos (drill-down)
        # ------------------------------------------------------------------
        proximos = sorted(titulos, key=lambda t: (t["data_vencimento"], -t["valor_aberto"]))[:8]
        vencimentos = [
            {
                "move_id": titulo["move_id"][0] if titulo["move_id"] else False,
                "documento": titulo["documento"] or "-",
                "parceiro": titulo["partner_id"][1] if titulo["partner_id"] else "Sem parceiro",
                "data": titulo["data_vencimento"].strftime("%d/%m/%Y"),
                "atrasado": titulo["data_vencimento"] < hoje,
                "tipo": titulo["tipo"],
                "valor": titulo["valor_aberto"],
            }
            for titulo in proximos
        ]

        entradas_periodo = sum(s["entradas_previstas"] for s in semanas)
        saidas_periodo = sum(s["saidas_previstas"] for s in semanas)

        return {
            "periodo": dias,
            "atualizado_em": fields.Datetime.now().strftime("%d/%m/%Y %H:%M"),
            "empresa": self.env.company.name,
            "moeda": moeda.symbol or "R$",
            "kpis": {
                "saldo_atual": saldo_atual,
                "entradas": entradas_periodo,
                "saidas": saidas_periodo,
                "recorrente_entradas": recorrente_entradas,
                "recorrente_saidas": recorrente_saidas,
                "saldo_projetado": saldo_atual + entradas_periodo - saidas_periodo,
                "atrasado_receber": atrasado_receber,
                "atrasado_pagar": atrasado_pagar,
            },
            "semanas": semanas,
            "projecao": projecao,
            "vencimentos": vencimentos,
            # Acrescentados sem mexer no que ja existia: o card semanal
            # com previsto e realizado continua igual.
            "ponto_minimo": ponto_minimo,
            "prontidao": prontidao,
            # Catálogo gerencial (21/09/2026): o que está para entrar e
            # sair, por categoria — "R$ 7 mil de rede credenciada e R$ 3
            # mil de tributos nas próximas semanas" em vez de uma soma só.
            "por_categoria": self._gz_por_categoria(titulos),
        }
