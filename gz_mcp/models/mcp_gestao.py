# -*- coding: utf-8 -*-
"""Ferramentas MCP de gestão financeira.

Cobrem quatro módulos que não tinham nenhuma porta pelo chat: fechamento
de competência, fluxo de caixa, alertas internos e a própria alçada.

Mais ``fatura_criar``, que é a peça que faltava para o assistente sair de
"consulta e conclui operações" para "faz o trabalho": criar a fatura do
zero a partir de cliente, descrição e valor.

Por que ferramenta específica e não ``create_record``
-----------------------------------------------------
O ``gz_mcp`` já expõe ``create_record`` genérico, controlado
pela allow-list. Ele criaria a fatura — sem consultar a conta habitual,
sem alçada, sem detecção de anomalia e sem consentimento.

A regra que vale para todo o portfólio: genérica para consulta e cadastro
simples; específica onde há regra de negócio que não pode ser contornada.
"""
import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolGestao(models.Model):
    _inherit = "ai.tool"

    # ==================================================================
    # Fechamento
    # ==================================================================
    @gz_mcp_tool("fechamento_situacao")
    def _gz_fechamento_situacao(self, params):
        """Responde "o que falta para fechar agosto?".

        Lê o mesmo checklist da tela — ``_gz_verificacoes()`` —, então
        não há uma segunda lista de regras a manter sincronizada.
        """
        Fechamento = self._gz_env("gz.fechamento.mes", "read")
        hoje = fields.Date.context_today(self)

        mes = params.get("mes")
        ano = params.get("ano")
        if not mes:
            # Sem mês informado, o interessante é o anterior: ninguém
            # fecha o mês corrente, fecha-se o que terminou.
            mes = 12 if hoje.month == 1 else hoje.month - 1
            ano = ano or (hoje.year - 1 if hoje.month == 1 else hoje.year)

        competencia = Fechamento.gz_abrir_competencia(
            ano=int(ano or hoje.year), mes=int(mes),
            company=self._gz_company())

        verificacoes = competencia._gz_verificacoes()
        pendentes = [v for v in verificacoes if v["quantidade"]]
        bloqueantes = [v for v in pendentes if v["bloqueante"]]

        return {
            "sucesso": True,
            "competencia": competencia.display_name,
            "situacao": competencia.state,
            "pode_fechar": not bloqueantes,
            "bloqueantes": [{
                "item": v["titulo"],
                "quantidade": v["quantidade"],
                "por_que_impede": v["detalhe"],
            } for v in bloqueantes],
            "para_revisar": [{
                "item": v["titulo"],
                "quantidade": v["quantidade"],
                "detalhe": v["detalhe"],
            } for v in pendentes if not v["bloqueante"]],
            "em_ordem": [v["titulo"] for v in verificacoes
                         if not v["quantidade"]],
            "observacao": _(
                "Bloqueante é a pendência cujo dano não se desfaz depois. "
                "As demais são para revisar e não impedem o fechamento."),
        }

    # ==================================================================
    # Fluxo de caixa
    # ==================================================================
    @gz_mcp_tool("fluxo_projetado")
    def _gz_fluxo_projetado(self, params):
        """Entradas e saídas previstas por semana, a partir dos títulos.

        Projeção sobre o que já existe em carteira — não é previsão
        estatística. Título vencido entra na primeira semana, porque é
        onde a cobrança precisa acontecer, não onde o dinheiro entrou.
        """
        Move = self._gz_env("account.move", "read")
        semanas = max(1, min(int(params.get("semanas") or 8), 26))
        hoje = fields.Date.context_today(self)
        fim = fields.Date.add(hoje, weeks=semanas)
        moeda = self._gz_company().currency_id

        empresas = self._gz_empresas_da_chamada()
        base = [
            ("company_id", "in", empresas.ids),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "<=", fim),
        ]
        receber = Move.search(base + [("move_type", "=", "out_invoice")])
        pagar = Move.search(base + [("move_type", "=", "in_invoice")])

        buckets = {}
        for registros, sinal in ((receber, 1), (pagar, -1)):
            for m in registros:
                venc = m.invoice_date_due or m.date or hoje
                if venc < hoje:
                    chave = _("vencido")
                else:
                    semana = (venc - hoje).days // 7
                    chave = _("semana %s") % (semana + 1)
                item = buckets.setdefault(
                    chave, {"entradas": 0.0, "saidas": 0.0})
                valor = abs(float(m.amount_residual))
                if sinal > 0:
                    item["entradas"] += valor
                else:
                    item["saidas"] += valor

        # Saldo INICIAL em caixa e bancos.
        #
        # O defeito que isto corrige: `acumulado` começava em zero, então
        # `saldo_projetado` era a VARIAÇÃO da carteira, não o saldo. Quem
        # perguntava "quanto tenho em caixa dia 30" recebia a soma
        # líquida dos títulos — resposta errada com cara de certa, porque
        # o número é plausível e nada indicava que faltava o ponto de
        # partida.
        saldo_inicial = self._gz_saldo_em_caixa(empresas)

        # Cheques a compensar entram como terceira perna.
        #
        # **O buraco que isto fecha.** Cheque pré-datado baixa o título
        # (sai de `payment_state in not_paid/partial`) mas o dinheiro
        # ainda não está no caixa (a conta transitória não é
        # `asset_cash`). Um cheque de R$ 5.000 com bom para dia 30 caía
        # exatamente entre as duas pernas e ficava INVISÍVEL na
        # projeção — errando para menos na entrada e para mais na saída,
        # em silêncio.
        #
        # Posicionado pela `effective_date`, que é quando o dinheiro
        # muda de mãos de verdade.
        for chave, entradas, saidas in self._gz_cheques_por_semana(
                empresas, hoje, semanas):
            item = buckets.setdefault(
                chave, {"entradas": 0.0, "saidas": 0.0})
            item["entradas"] += entradas
            item["saidas"] += saidas

        # Contratos recorrentes entram como quarta perna.
        #
        # **O buraco que isto fecha.** O contrato `running` gera fatura
        # no futuro — receita (ou despesa) CERTA que ainda não é título
        # em carteira. Sem esta perna, o fluxo de 90 dias subestimava a
        # entrada exatamente do que é mais previsível: a mensalidade do
        # convênio que fatura todo dia 5 há dois anos.
        #
        # Cada contrato pode cair mais de uma vez no horizonte (mensal
        # em 12 semanas = 3 ocorrências), então projeta-se ciclo a
        # ciclo com o `_next_date` do próprio contrato — que respeita o
        # dia fixo de faturamento (`gz_dia_faturamento`).
        for chave, entradas, saidas in self._gz_recorrentes_por_semana(
                empresas, hoje, semanas):
            item = buckets.setdefault(
                chave, {"entradas": 0.0, "saidas": 0.0})
            item["entradas"] += entradas
            item["saidas"] += saidas

        ordem = [_("vencido")] + [
            _("semana %s") % i for i in range(1, semanas + 1)]
        linhas, acumulado = [], saldo_inicial
        for chave in ordem:
            if chave not in buckets:
                continue
            item = buckets[chave]
            saldo = item["entradas"] - item["saidas"]
            acumulado += saldo
            linhas.append({
                "periodo": chave,
                "entradas": round(item["entradas"], 2),
                "saidas": round(item["saidas"], 2),
                "saldo": round(saldo, 2),
                "acumulado": round(acumulado, 2),
            })

        return {
            "sucesso": True,
            **self._gz_bloco_empresas(),
            "moeda": moeda.name,
            "semanas": semanas,
            "saldo_inicial": round(saldo_inicial, 2),
            "periodos": linhas,
            "variacao_prevista": round(acumulado - saldo_inicial, 2),
            "saldo_projetado": round(acumulado, 2),
            # Mantido por compatibilidade com quem já lê esta chave; o
            # escopo agora é maior, e a chave abaixo diz qual é.
            "inclui_cheques_a_compensar": True,
            "inclui_pagamentos_em_transito": True,
            "observacao": _(
                "saldo_projetado = saldo_inicial em caixa e bancos MAIS a "
                "variação dos títulos em carteira MAIS o dinheiro EM "
                "TRÂNSITO — todo pagamento registrado e ainda não "
                "confirmado pelo extrato, cheque ou não, cada um "
                "posicionado na data em que o dinheiro muda de mãos. "
                "Até 29/08/2026 só o cheque pré-datado entrava aqui, e "
                "um PIX não conciliado ficava fora da projeção inteira. "
                "Projeção sobre o que já existe, não previsão "
                "estatística: não considera despesa recorrente sem título "
                "lançado nem contrato ainda não faturado."),
        }

    def _gz_recorrentes_por_semana(self, empresas, hoje, semanas):
        """Parcelas futuras dos contratos `running` dentro do horizonte.

        Devolve tuplas (chave_da_semana, entradas, saidas), como a perna
        dos cheques — o chamador soma no mesmo bucket.

        O valor do ciclo é a soma das linhas (`quantity * price_unit`):
        o modelo do kit não tem um total armazenado. Contrato de VENDA
        (`out_invoice`) entra como entrada; o de COMPRA — aluguel,
        software por assinatura — como saída. Ignorar a despesa
        recorrente inflaria o saldo projetado com o mesmo silêncio que
        antes o desinflava.

        `date_end` é respeitado: contrato que termina dentro do
        horizonte para de contribuir no ciclo seguinte ao fim. E o teto
        de 60 ciclos por contrato é cinto de segurança contra um
        `_next_date` que não avance (dado corrompido): sem ele, o laço
        seria infinito dentro de uma ferramenta de leitura.
        """
        # O modelo vem do `base_accounting_kit`. Numa base sem o kit a
        # perna simplesmente não existe — mesma tolerância do resto do
        # gz_mcp com módulo opcional.
        if "account.recurring.invoice" not in self.env:
            return []
        Contrato = self.env["account.recurring.invoice"].sudo()
        contratos = Contrato.search([
            ("company_id", "in", empresas.ids),
            ("state", "=", "running"),
            ("date_next", "!=", False),
        ])
        fim = fields.Date.add(hoje, weeks=semanas)
        resultado = []
        for c in contratos:
            valor = sum(l.quantity * l.price_unit for l in c.line_ids)
            if not valor:
                continue
            entrada = c.move_type == "out_invoice"
            data, ciclos = c.date_next, 0
            while data and data <= fim and ciclos < 60:
                if c.date_end and data > c.date_end:
                    break
                if data >= hoje:
                    semana = (data - hoje).days // 7
                    chave = _("semana %s") % (semana + 1)
                    resultado.append(
                        (chave, valor if entrada else 0.0,
                         0.0 if entrada else valor))
                data = c._next_date(data)
                ciclos += 1
        return resultado

    def _gz_cheques_por_semana(self, empresas, hoje, semanas):
        """Dinheiro EM TRÂNSITO: registrado e não confirmado pelo extrato.

        O nome preserva `cheques` por compatibilidade — há chamador
        externo — mas o escopo é maior desde 29/08/2026: todo pagamento
        `in_process`, e não só o que tem `effective_date` (que na prática
        era só cheque pré-datado).

        Devolve ``(chave_da_semana, entradas, saidas)``, posicionando
        cada cheque pela data em que compensa — não pela data em que foi
        registrado.

        Usa `account.payment` em estado `in_process`: é o estado do
        pagamento registrado e ainda não confirmado pelo extrato, que é
        exatamente a situação de um cheque a compensar. Cheque já
        conciliado saiu do `in_process` e virou saldo em caixa, então
        contá-lo aqui seria dobrar.

        Sem `effective_date` no banco (base sem base_accounting_kit),
        devolve vazio em vez de posicionar tudo em hoje — o que
        produziria um pico falso na primeira semana.
        """
        Payment = self.env.get("account.payment")
        if Payment is None:
            return []

        fim = fields.Date.add(hoje, weeks=semanas)
        # TODO pagamento em trânsito, não só o que tem `effective_date`.
        #
        # A versão anterior filtrava `effective_date != False`, que na
        # prática só pegava CHEQUE pré-datado — o único que preenche esse
        # campo. Um PIX ou TED registrado e ainda não conciliado ficava
        # de fora, e ele cai no mesmo buraco pelo mesmo motivo: saiu da
        # carteira (residual zero) e não chegou ao saldo (está na conta
        # pendente, que não é `asset_cash`).
        #
        # A correção anterior parou no sintoma. Cheque é UM caso de
        # dinheiro em trânsito, não a categoria.
        #
        # `effective_date or date` para posicionar: o cheque bom para o
        # dia 30 é entrada do dia 30; o PIX de ontem é de ontem.
        pagamentos = Payment.sudo().search([
            ("company_id", "in", empresas.ids),
            ("state", "=", "in_process"),
        ])
        tem_efetiva = "effective_date" in Payment._fields
        pagamentos = pagamentos.filtered(
            lambda p: ((p.effective_date if tem_efetiva and p.effective_date
                        else p.date) or fim) <= fim)

        por_semana = {}
        for pagamento in pagamentos:
            # `effective_date or date`: sem a reserva, o PIX que agora
            # entra na busca chegaria aqui com `data = False` e a
            # comparação levantaria TypeError — derrubando a projeção
            # inteira, e não só aquele pagamento.
            data = (pagamento.effective_date
                    if tem_efetiva and pagamento.effective_date
                    else pagamento.date)
            if not data:
                continue
            if data < hoje:
                chave = _("vencido")
            else:
                chave = _("semana %s") % ((data - hoje).days // 7 + 1)
            entradas, saidas = por_semana.setdefault(chave, [0.0, 0.0])
            valor = abs(float(pagamento.amount or 0.0))
            if pagamento.payment_type == "inbound":
                por_semana[chave] = [entradas + valor, saidas]
            else:
                por_semana[chave] = [entradas, saidas + valor]
        return [(chave, v[0], v[1]) for chave, v in por_semana.items()]

    def _gz_saldo_em_caixa(self, empresas):
        """Saldo contábil das contas de caixa e bancos, hoje.

        Usa `account.move.line` postadas em contas `asset_cash` — o
        saldo do RAZÃO, não o do extrato bancário. A diferença entre os
        dois é justamente o que a conciliação resolve, e projetar sobre
        o extrato ignoraria cheque emitido e não compensado.

        `balance` já vem na moeda da empresa, então a soma é direta.
        """
        # Passa pelo gate de acesso antes do SQL: o `_gz_env` levanta se
        # o modelo não estiver liberado, e SQL cru não passaria por
        # `ir.rule` nenhuma.
        self._gz_env("account.move.line", "read")
        self.env["account.move.line"].flush_model(
            ["balance", "account_id", "move_id", "company_id"])
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(aml.balance), 0.0)
              FROM account_move_line aml
              JOIN account_account acc ON acc.id = aml.account_id
              JOIN account_move mv ON mv.id = aml.move_id
             WHERE aml.company_id IN %s
               AND acc.account_type = 'asset_cash'
               AND mv.state = 'posted'
            """, (tuple(empresas.ids) or (0,),))
        return float(self.env.cr.fetchone()[0] or 0.0)

    # ==================================================================
    # Alertas
    # ==================================================================
    @gz_mcp_tool("alertas_recentes")
    def _gz_alertas_recentes(self, params):
        """O que o sistema avisou, e se o aviso chegou a alguém."""
        Alerta = self._gz_env("gz.alerta", "read")
        horas = max(1, min(int(params.get("horas") or 24), 720))
        limite = fields.Datetime.subtract(fields.Datetime.now(), hours=horas)

        dominio = [
            ("company_id", "in", self._gz_empresas_da_chamada().ids),
            ("create_date", ">=", limite),
        ]
        if params.get("severidade"):
            dominio.append(("severidade", "=", params["severidade"]))

        alertas = Alerta.search(dominio, order="create_date desc", limit=50)
        nao_entregues = alertas.filtered(
            lambda a: not a.canais_enviados
            or a.canais_enviados == _("nenhum"))

        return {
            "sucesso": True,
            **self._gz_bloco_empresas(),
            "total": len(alertas),
            "nao_entregues": len(nao_entregues),
            "alertas": [{
                "quando": str(a.create_date),
                "severidade": a.severidade,
                "titulo": a.titulo,
                "mensagem": a.mensagem,
                "entregue_por": a.canais_enviados or "",
                "falhas": a.falhas or "",
            } for a in alertas],
            "observacao": _(
                "Alerta emitido e não entregue costuma significar "
                "destinatário mal configurado — vale conferir em "
                "Configuração > Alertas Financeiros.") if nao_entregues
            else "",
        }

    # ==================================================================
    # Alçada
    # ==================================================================
    @gz_mcp_tool("alcada_consultar")
    def _gz_alcada_consultar(self, params):
        """Até quanto o usuário da conversa pode movimentar.

        Existe para evitar o atrito de descobrir o limite ao ser recusado:
        saber antes muda a conversa de "tente e veja" para "isso vai
        precisar de aprovação, quer que eu já encaminhe?".
        """
        usuario = self.env["res.users"].browse(self._effective_uid())
        limite = usuario.gz_alcada_maxima or 0.0
        aprovador = self._gz_aprovador_de(usuario)

        return {
            "sucesso": True,
            "usuario": usuario.name,
            "alcada": limite,
            "sem_limite": not limite,
            "aprovador": aprovador.name if aprovador else "",
            "moeda": usuario.company_id.currency_id.name,
            "observacao": (
                _("Sem limite configurado: este usuário pode movimentar "
                  "qualquer valor pelas ferramentas.") if not limite
                else _("Operações acima de %(limite).2f são recusadas por "
                       "inteiro e viram tarefa de aprovação%(quem)s.")
                % {"limite": limite,
                   "quem": (_(" para %s") % aprovador.name
                            if aprovador else "")}),
        }

    # ==================================================================
    # Criar fatura
    # ==================================================================
    @gz_mcp_tool("fatura_criar")
    def _gz_fatura_criar(self, params):
        """Cria uma fatura em rascunho a partir de cliente, item e valor.

        Consulta a classificação habitual para a conta, aplica alçada e
        devolve os sinais de anomalia — nada disso o ``create_record``
        genérico faria.

        Nasce sempre em RASCUNHO. Postar é ``move_lancar``, que tem
        consentimento próprio: criar e lançar num passo só tiraria do
        humano a única conferência que existe.
        """
        Move = self._gz_env("account.move", "create")
        Partner = self._gz_env("res.partner", "read")

        move_type = params.get("move_type") or "out_invoice"
        if move_type not in ("out_invoice", "in_invoice"):
            raise UserError(_(
                "move_type deve ser out_invoice (cliente) ou in_invoice "
                "(fornecedor)."))

        parceiro = self._gz_parceiro_de(params, Partner)
        linhas = params.get("linhas")
        if not linhas:
            if not params.get("descricao") or params.get("valor") is None:
                raise UserError(_(
                    "Informe 'linhas', ou 'descricao' e 'valor' para uma "
                    "linha única."))
            linhas = [{
                "descricao": params["descricao"],
                "valor": params["valor"],
                "quantidade": params.get("quantidade") or 1,
            }]

        total = sum(
            float(l.get("valor") or 0) * float(l.get("quantidade") or 1)
            for l in linhas)

        self._gz_verificar_alcada(
            total,
            _("Criação de fatura para %s") % parceiro.display_name,
            documento=parceiro,
            detalhes={
                _("Parceiro"): parceiro.display_name,
                _("Tipo"): move_type,
                _("Total"): "%.2f" % total,
            },
        )

        Memoria = self.env["gz.conta.memoria"]
        vals_linhas, razoes = [], []
        for linha in linhas:
            vals = {
                "name": (linha.get("descricao") or "")[:200],
                "quantity": float(linha.get("quantidade") or 1),
                "price_unit": float(linha.get("valor") or 0),
            }
            conta_id = linha.get("account_id")
            if not conta_id:
                sugestao = Memoria.gz_sugerir(
                    parceiro, descricao=linha.get("descricao"),
                    move_type=move_type, company=self._gz_company())
                if sugestao.get("account_id"):
                    conta_id = sugestao["account_id"]
                    razoes.append(sugestao["razao"])
                elif sugestao.get("indefinido"):
                    razoes.append(sugestao["razao"])
            if conta_id:
                vals["account_id"] = conta_id
            vals_linhas.append((0, 0, vals))

        vals_move = {
            "move_type": move_type,
            "partner_id": parceiro.id,
            "invoice_date": params.get("data") or fields.Date.context_today(
                self),
            "company_id": self._gz_company().id,
            "invoice_line_ids": vals_linhas,
        }
        # RT27 E12: competência (mês do serviço) e total do contrato só são GRAVADOS — a
        # normalização para o fim do mês e o valor do serviço do embutido são do focus
        # (`_gz_normalizar_competencia_vals`, `_gz_rt_preparar_fatura`). Nenhuma conta aqui.
        if params.get("competencia"):
            vals_move["taxable_supply_date"] = params["competencia"]
        if params.get("total_contratado") not in (None, ""):
            vals_move["gz_rt_total_contratado"] = float(params["total_contratado"])
        move = Move.create(vals_move)
        if params.get("vencimento"):
            move.invoice_date_due = params["vencimento"]

        return {
            "sucesso": True,
            "move_id": move.id,
            "numero": move.name,
            "parceiro": parceiro.display_name,
            "total": float(move.amount_total),
            "competencia": str(move.taxable_supply_date or ""),
            "total_contratado": float(move.gz_rt_total_contratado or 0) or None,
            "estado": move.state,
            "classificacao": razoes or [_(
                "Sem histórico para este parceiro: a conta ficou como o "
                "Odoo definiu por padrão. Confira antes de lançar.")],
            "conferencia_de_risco": self._gz_bloco_de_alertas(
                self._gz_sinais_de_anomalia(
                    parceiro, move.amount_total,
                    data=move.invoice_date, move_type=move_type,
                    ignorar_move=move)),
            "aviso": _(
                "A fatura ficou em RASCUNHO. Revise e lance com "
                "move_lancar."),
        }

    def _gz_parceiro_de(self, params, Partner):
        if params.get("partner_id"):
            parceiro = Partner.browse(params["partner_id"]).exists()
            if not parceiro:
                raise UserError(_("Parceiro %s não encontrado.")
                                % params["partner_id"])
            return parceiro

        if params.get("documento"):
            documento = "".join(
                c for c in str(params["documento"]) if c.isdigit())
            self.env.cr.execute(
                """
                SELECT id FROM res_partner
                 WHERE vat IS NOT NULL
                   AND regexp_replace(vat, '\\D', '', 'g') = %s
                 ORDER BY id LIMIT 1
                """, (documento,))
            achado = self.env.cr.fetchone()
            if achado:
                return Partner.browse(achado[0])
            raise UserError(_(
                "Nenhum parceiro cadastrado com o documento %s. Cadastre "
                "antes de faturar — o cadastro é o que liga a fatura ao "
                "contas a receber.") % params["documento"])

        if params.get("nome"):
            candidatos = Partner.search(
                [("name", "ilike", params["nome"])], limit=5)
            if not candidatos:
                raise UserError(_("Nenhum parceiro com nome parecido com "
                                  "'%s'.") % params["nome"])
            if len(candidatos) > 1:
                raise UserError(_(
                    "Mais de um parceiro corresponde a '%(nome)s'. Informe "
                    "o partner_id:\n\n%(lista)s"
                ) % {
                    "nome": params["nome"],
                    "lista": "\n".join(
                        "• %s — %s (%s)" % (p.id, p.display_name, p.vat or "—")
                        for p in candidatos),
                })
            return candidatos

        raise UserError(_(
            "Informe partner_id, documento (CNPJ/CPF) ou nome do parceiro."))
