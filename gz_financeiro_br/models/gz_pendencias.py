# -*- coding: utf-8 -*-
"""Pendências do financeiro: a fila de trabalho, não o retrato.

O que resolve
-------------
O painel mostra situação — quanto entrou, quanto saiu, o que vence. Isso
responde "como estamos", e é o que se olha uma vez por dia.

O que ninguém tinha era a outra pergunta: **o que precisa ser feito
agora?**

Fatura em rascunho parada há vinte dias. Pagamento registrado e não
conciliado. Linha de extrato importada e pendente. Nota fiscal recebida
sem lançar. Cada uma dessas é trabalho parado, e nenhuma aparece até
alguém procurar.

O tempo parado é o dado que importa
-----------------------------------
Uma fatura em rascunho há dois dias está em andamento. Há vinte, foi
esquecida — e a diferença entre as duas não está em nenhum lugar do
Odoo hoje.

Por isso cada pendência traz há quantos dias está parada, e a lista vem
ordenada por isso: o mais antigo primeiro, porque é o que tem mais chance
de já ter virado problema.

Por que uma tela e não um card
------------------------------
Card no painel compete por espaço com os indicadores, e acaba mostrando
só a contagem. Fila de trabalho precisa de nome, valor e o botão que
resolve — e isso não cabe num card.
"""
import logging
from datetime import timedelta

from odoo import _, api, fields, models


# Dias que uma linha de extrato pode ficar sem ninguém decidir o que ela
# é, antes de virar pendência própria.
#
# Vinte e um, e não sete: a importação nesta casa não é diária, e cobrar
# uma linha da semana passada geraria alarme em cima do fluxo normal.
# Verificação que dispara sempre vira ruído, e ruído faz o operador
# ignorar também as que importam.
DIAS_EXTRATO_ESQUECIDO = 21

_logger = logging.getLogger(__name__)

# Acima disso, "parado" vira "esquecido". Não é regra contábil — é o
# ponto em que vale destacar em vez de só listar.
DIAS_ATENCAO = 7
DIAS_CRITICO = 20


class GzPendenciasFinanceiro(models.AbstractModel):
    _name = "gz.pendencias.financeiro"
    _description = "Pendências do financeiro"

    # ------------------------------------------------------------------
    # Entrada única
    # ------------------------------------------------------------------
    @api.model
    def get_pendencias(self):
        hoje = fields.Date.context_today(self)
        empresas = self.env.companies.ids or [self.env.company.id]

        blocos = [
            self._gz_faturas_rascunho(empresas, hoje),
            self._gz_pagamentos_nao_conciliados(empresas, hoje),
            self._gz_extrato_pendente(empresas, hoje),
            # Logo depois do bloco geral, e não no fim: quem lê a lista
            # de cima para baixo vê "há 40 linhas a conciliar" e, em
            # seguida, "3 delas estão paradas há mais de 21 dias". A
            # segunda é a que exige ação, e separá-las é o ponto.
            self._gz_extrato_esquecido(empresas, hoje),
            self._gz_notas_a_lancar(empresas, hoje),
            self._gz_sem_conta_contabil(empresas, hoje),
            self._gz_sem_vencimento(empresas, hoje),
            self._gz_sem_parceiro(empresas, hoje),
            self._gz_possiveis_duplicatas(empresas, hoje),
            self._gz_vencidas_sem_cobranca(empresas, hoje),
            self._gz_notas_canceladas(empresas, hoje),
            self._gz_contas_sem_extrato(empresas, hoje),
            self._gz_perda_provavel(empresas, hoje),
            self._gz_cheques_vencidos(empresas, hoje),
        ]
        blocos = [b for b in blocos if b and b["quantidade"]]

        # Mais itens primeiro: o bloco com trinta pendências merece
        # atenção antes do que tem duas.
        blocos.sort(key=lambda b: -b["quantidade"])

        total = sum(b["quantidade"] for b in blocos)
        return {
            "atualizado_em": fields.Datetime.now().strftime("%d/%m/%Y %H:%M"),
            "empresa": self.env.company.name,
            "moeda": self.env.company.currency_id.symbol or "R$",
            "total": total,
            "blocos": blocos,
            "resumo": self._gz_resumo(total, blocos),
        }

    # ------------------------------------------------------------------
    # Blocos
    # ------------------------------------------------------------------
    def _gz_faturas_rascunho(self, empresas, hoje, limite=10):
        """Faturas que nunca foram postadas.

        Rascunho não existe para a contabilidade: não entra no resultado,
        não aparece no a pagar, não gera obrigação. Uma fatura de
        fornecedor esquecida em rascunho é uma despesa que não está sendo
        contada.
        """
        Move = self.env["account.move"].sudo()
        dominio = [
            ("company_id", "in", empresas),
            ("state", "=", "draft"),
            ("move_type", "in", ("out_invoice", "in_invoice",
                                 "out_refund", "in_refund")),
        ]
        registros = Move.search(dominio, order="create_date", limit=limite)
        total = Move.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "rascunhos",
            "titulo": _("Faturas em rascunho"),
            "explicacao": _(
                "Rascunho não existe para a contabilidade: não entra no "
                "resultado nem no a pagar. Fatura de fornecedor esquecida "
                "aqui é despesa que não está sendo contada."),
            "quantidade": total,
            "acao": "account.action_move_out_invoice_type",
            "itens": [self._gz_item(
                m, m.create_date.date() if m.create_date else hoje, hoje,
                titulo=m.partner_id.display_name or _("(sem parceiro)"),
                detalhe=m.name or _("(sem número)"),
                valor=abs(float(m.amount_total or 0)),
            ) for m in registros],
        }

    def _gz_pagamentos_nao_conciliados(self, empresas, hoje, limite=10):
        """Pagamentos registrados que o extrato ainda não confirmou.

        É a maior fonte de confusão do módulo: o operador registra o
        pagamento, ele fica em 'in_process', e parece que não funcionou.

        Não funcionou mesmo, no sentido que importa — o dinheiro não foi
        confirmado como saído até a conciliação bancária casar com o
        extrato.
        """
        Payment = self.env.get("account.payment")
        if Payment is None:
            return None
        Payment = Payment.sudo()

        dominio = [
            ("company_id", "in", empresas),
            ("state", "=", "in_process"),
        ]
        registros = Payment.search(dominio, order="date", limit=limite)
        total = Payment.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "pagamentos",
            "titulo": _("Pagamentos aguardando conciliação"),
            "explicacao": _(
                "Registrados no sistema, ainda não confirmados pelo "
                "extrato. Ficam assim até a conciliação bancária casar "
                "com o movimento no banco — não é erro, é o meio do "
                "caminho."),
            "quantidade": total,
            "acao": "account.action_account_payments",
            "itens": [self._gz_item(
                p, p.date or hoje, hoje,
                titulo=p.partner_id.display_name or p.memo or _("(sem parceiro)"),
                detalhe=p.name or "",
                valor=abs(float(p.amount or 0)),
            ) for p in registros],
        }

    def _gz_extrato_pendente(self, empresas, hoje, limite=10):
        """Linhas de extrato importadas e não conciliadas."""
        Linha = self.env["account.bank.statement.line"].sudo()
        dominio = [
            ("company_id", "in", empresas),
            ("is_reconciled", "=", False),
        ]
        registros = Linha.search(dominio, order="date", limit=limite)
        total = Linha.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "extrato",
            "titulo": _("Linhas de extrato a conciliar"),
            "explicacao": _(
                "Importadas do banco e ainda sem contrapartida. Enquanto "
                "houver linha aqui, o saldo contábil não bate com o do "
                "banco."),
            "quantidade": total,
            "acao": "gz_financeiro_br.action_gz_conciliacao",
            "itens": [self._gz_item(
                l, l.date or hoje, hoje,
                titulo=(l.payment_ref or _("(sem histórico)"))[:60],
                detalhe=l.journal_id.name or "",
                valor=abs(float(l.amount or 0)),
            ) for l in registros],
        }

    def _gz_extrato_esquecido(self, empresas, hoje, limite=10):
        """Linhas de extrato paradas, que NINGUÉM decidiu o que são.

        **A diferença para o bloco `extrato`, e por que valem os dois.**
        Aquele lista tudo que não foi conciliado — inclusive a linha que
        chegou ontem, e que é normal estar ali. Este lista só o que
        está parado há tempo demais.

        Misturar os dois esconde o segundo: numa importação semanal, as
        quarenta linhas novas afogam as três que estão lá desde março. E
        são essas três que importam, porque enquanto existirem o saldo
        contábil não bate com o do banco — e ninguém sabe por quê.

        **Quem ADIOU conscientemente não aparece aqui.** O
        `extrato_adiar` agenda uma atividade com prazo e responsável;
        essa linha tem dono e data, e cobrá-la de novo seria ruído. O
        que este bloco procura é o oposto: a linha que ninguém tocou.

        A distinção é a mesma que separa "conta nova" de "conta que
        ninguém concilia" no bloco de extrato ausente — e é ela que
        impede a lista de virar barulho que o operador aprende a
        ignorar.
        """
        Linha = self.env["account.bank.statement.line"].sudo()
        limite_data = hoje - timedelta(days=DIAS_EXTRATO_ESQUECIDO)
        dominio = [
            ("company_id", "in", empresas),
            ("is_reconciled", "=", False),
            ("date", "<", limite_data),
        ]
        candidatos = Linha.search(dominio, order="date")
        if not candidatos:
            return None

        # Tira as que têm atividade aberta — foram adiadas de propósito.
        #
        # Uma busca só para o conjunto, e não `activity_ids` por linha:
        # o campo é computado a partir de `mail.activity`, e lê-lo em
        # laço seria uma consulta por linha.
        #
        # B16 (09/10/2026): o `extrato_adiar` agenda a atividade no
        # LANÇAMENTO da linha (account.move), não na linha — e aqui só se
        # procurava na linha. Toda linha adiada continuava cobrada como
        # esquecida. Procura nos dois lugares.
        atividades = self.env["mail.activity"].sudo().search([
            "|",
            "&", ("res_model", "=", "account.bank.statement.line"),
            ("res_id", "in", candidatos.ids),
            "&", ("res_model", "=", "account.move"),
            ("res_id", "in", candidatos.mapped("move_id").ids),
        ])
        linhas_com_dono = set(atividades.filtered(
            lambda a: a.res_model == "account.bank.statement.line"
        ).mapped("res_id"))
        movs_com_dono = set(atividades.filtered(
            lambda a: a.res_model == "account.move").mapped("res_id"))
        esquecidas = candidatos.filtered(
            lambda l: l.id not in linhas_com_dono
            and l.move_id.id not in movs_com_dono)
        if not esquecidas:
            return None

        return {
            "codigo": "extrato_esquecido",
            "titulo": _("Linhas de extrato paradas há mais de %s dias")
            % DIAS_EXTRATO_ESQUECIDO,
            "explicacao": _(
                "Entraram no extrato e ninguém decidiu o que são — nem "
                "conciliou, nem adiou. Enquanto estiverem aqui, o saldo "
                "contábil não bate com o do banco, e a diferença não "
                "tem explicação registrada em lugar nenhum.\n\n"
                "Se não souber o que é alguma, use 'adiar' com o motivo: "
                "vira tarefa com prazo e sai desta lista."),
            "quantidade": len(esquecidas),
            "acao": "gz_financeiro_br.action_gz_conciliacao",
            "itens": [self._gz_item(
                l, l.date or hoje, hoje,
                titulo=(l.payment_ref or _("(sem histórico)"))[:60],
                detalhe=_("%(diario)s — parada há %(dias)s dias") % {
                    "diario": l.journal_id.name or "",
                    "dias": (hoje - l.date).days if l.date else 0},
                valor=abs(float(l.amount or 0)),
            ) for l in esquecidas[:limite]],
        }

    def _gz_notas_a_lancar(self, empresas, hoje, limite=10):
        """NF-e e NFS-e recebidas que ainda não viraram fatura.

        Plugável: só existe se o gz_importacao_mcp_notas estiver
        instalado. Mesmo padrão das verificações do fechamento.
        """
        Nota = self.env.get("gz.nfe.recebida")
        if Nota is None:
            return None
        Nota = Nota.sudo()

        dominio = [
            ("company_id", "in", empresas),
            ("estado_lancamento", "=", "pendente"),
            ("aproveitavel", "=", True),
        ]
        registros = Nota.search(dominio, order="data_emissao", limit=limite)
        total = Nota.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "notas",
            "titulo": _("Notas fiscais a lançar"),
            "explicacao": _(
                "Recebidas da Receita e ainda sem fatura no sistema. "
                "Cada uma é uma despesa ou um crédito que não está na "
                "contabilidade."),
            "quantidade": total,
            "acao": "gz_importacao_mcp_notas.action_gz_nfe_recebida",
            "itens": [self._gz_item(
                n, n.data_emissao or hoje, hoje,
                titulo=n.emitente_nome or _("(sem emitente)"),
                detalhe=n.numero or n.chave[:12],
                valor=abs(float(n.valor_total or 0)),
            ) for n in registros],
        }

    def _gz_sem_conta_contabil(self, empresas, hoje, limite=10):
        """Faturas postadas cuja despesa caiu em conta genérica.

        É o problema da gasolina em CPV: a nota entra, ninguém repara na
        conta, e o relatório de despesas por natureza fica inútil.

        Só olha faturas de fornecedor: em venda a conta de receita
        raramente é o problema.
        """
        Linha = self.env["account.move.line"].sudo()
        limite_data = hoje - timedelta(days=90)

        # Conta padrão do diário de compras: quando a linha ficou com
        # ela, ninguém escolheu nada.
        diarios = self.env["account.journal"].sudo().search([
            ("company_id", "in", empresas),
            ("type", "=", "purchase"),
        ])
        contas_padrao = diarios.mapped("default_account_id").ids
        if not contas_padrao:
            return None

        dominio = [
            ("company_id", "in", empresas),
            ("parent_state", "=", "posted"),
            ("move_id.move_type", "=", "in_invoice"),
            ("account_id", "in", contas_padrao),
            ("display_type", "=", "product"),
            ("date", ">=", limite_data),
        ]
        registros = Linha.search(dominio, order="date desc", limit=limite)
        total = Linha.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "conta_generica",
            "titulo": _("Despesas em conta genérica"),
            "explicacao": _(
                "Lançadas na conta padrão do diário, sem alguém escolher "
                "a natureza. O relatório de despesas por conta fica sem "
                "sentido, e é o tipo de coisa que só aparece no "
                "fechamento."),
            "quantidade": total,
            "acao": False,
            "itens": [self._gz_item(
                l.move_id, l.date or hoje, hoje,
                titulo=l.partner_id.display_name or _("(sem parceiro)"),
                detalhe=(l.name or "")[:50],
                valor=abs(float(l.balance or 0)),
            ) for l in registros],
        }

    def _gz_sem_vencimento(self, empresas, hoje, limite=10):
        """Títulos em aberto sem data de vencimento.

        Some do aging, some do fluxo de caixa, e some da régua de
        cobrança. Um título sem vencimento é dinheiro que ninguém vai
        cobrar porque ninguém sabe que está atrasado.
        """
        Linha = self.env["account.move.line"].sudo()
        dominio = [
            ("company_id", "in", empresas),
            ("parent_state", "=", "posted"),
            ("reconciled", "=", False),
            ("amount_residual", "!=", 0),
            ("account_id.account_type", "in",
             ("asset_receivable", "liability_payable")),
            ("date_maturity", "=", False),
        ]
        registros = Linha.search(dominio, order="date", limit=limite)
        total = Linha.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "sem_vencimento",
            "titulo": _("Títulos sem vencimento"),
            "explicacao": _(
                "Somem do aging, do fluxo de caixa e da régua de "
                "cobrança. É dinheiro que ninguém vai cobrar porque "
                "ninguém sabe que está atrasado."),
            "quantidade": total,
            "acao": False,
            "itens": [self._gz_item(
                l.move_id, l.date or hoje, hoje,
                titulo=l.partner_id.display_name or _("(sem parceiro)"),
                detalhe=l.move_id.name or "",
                valor=abs(float(l.amount_residual or 0)),
            ) for l in registros],
        }

    def _gz_sem_parceiro(self, empresas, hoje, limite=10):
        """Faturas postadas sem parceiro.

        Somem do aging, da régua de cobrança e de qualquer relatório por
        cliente ou fornecedor. O valor está na contabilidade, mas ninguém
        consegue perguntar de quem é.
        """
        Move = self.env["account.move"].sudo()
        dominio = [
            ("company_id", "in", empresas),
            ("state", "=", "posted"),
            ("move_type", "in", ("out_invoice", "in_invoice",
                                 "out_refund", "in_refund")),
            ("partner_id", "=", False),
        ]
        registros = Move.search(dominio, order="date desc", limit=limite)
        total = Move.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "sem_parceiro",
            "titulo": _("Faturas sem parceiro"),
            "explicacao": _(
                "Somem do aging, da cobrança e de qualquer relatório por "
                "cliente. O valor está na contabilidade, mas ninguém "
                "consegue perguntar de quem é."),
            "quantidade": total,
            "acao": False,
            "itens": [self._gz_item(
                m, m.invoice_date or m.date or hoje, hoje,
                titulo=m.name or _("(sem número)"),
                detalhe=(m.ref or "")[:50],
                valor=abs(float(m.amount_total or 0)),
            ) for m in registros],
        }

    def _gz_possiveis_duplicatas(self, empresas, hoje, limite=10):
        """Mesmo fornecedor, mesmo valor, datas próximas.

        É o erro mais caro do contas a pagar: a nota chega por dois
        caminhos — e-mail e XML, por exemplo — e alguém lança as duas.
        Paga-se duas vezes, e a diferença só aparece na conciliação, se
        aparecer.

        Trinta dias de janela: acima disso, cobrança mensal do mesmo
        valor vira falso positivo constante — assinatura, aluguel,
        mensalidade.
        """
        limite_data = hoje - timedelta(days=90)
        self.env.cr.execute(
            """
            SELECT m1.id, m1.partner_id, m1.amount_total, m1.invoice_date
              FROM account_move m1
              JOIN account_move m2
                ON m2.partner_id = m1.partner_id
               AND m2.company_id = m1.company_id
               AND ROUND(m2.amount_total::numeric, 2)
                 = ROUND(m1.amount_total::numeric, 2)
               -- `>` e não `<>`: o join é SIMÉTRICO, então o par (A,B)
               -- voltava duas vezes — como m1=A e como m1=B — e a
               -- contagem exibia 2 para uma única duplicata.
               AND m2.id > m1.id
               AND m2.move_type = m1.move_type
               AND m2.state = 'posted'
               AND ABS(m2.invoice_date - m1.invoice_date) <= 30
             WHERE m1.company_id = ANY(%s)
               AND m1.state = 'posted'
               AND m1.move_type = 'in_invoice'
               AND m1.partner_id IS NOT NULL
               AND m1.invoice_date >= %s
               AND m1.amount_total > 0
             GROUP BY m1.id, m1.partner_id, m1.amount_total, m1.invoice_date
             ORDER BY m1.invoice_date DESC
            """,
            (empresas, limite_data),
        )
        linhas = self.env.cr.fetchall()
        if not linhas:
            return None

        Move = self.env["account.move"].sudo()
        registros = Move.browse([l[0] for l in linhas[:limite]])
        return {
            "codigo": "duplicatas",
            "titulo": _("Possíveis faturas duplicadas"),
            "explicacao": _(
                "Mesmo fornecedor, mesmo valor, menos de 30 dias entre "
                "elas. É o erro mais caro do contas a pagar — a nota "
                "chega por dois caminhos e alguém lança as duas.\n\n"
                "Pode ser legítimo: cobrança quinzenal, duas compras "
                "iguais. Confira antes de mexer."),
            "quantidade": len(linhas),
            "acao": False,
            "itens": [self._gz_item(
                m, m.invoice_date or hoje, hoje,
                titulo=m.partner_id.display_name or "",
                detalhe=m.name or "",
                valor=abs(float(m.amount_total or 0)),
            ) for m in registros],
        }

    def _gz_vencidas_sem_cobranca(self, empresas, hoje, limite=10):
        """Vencidas há mais de uma semana e nunca cobradas.

        Só existe com o gz_cobranca_br. Fatura que passou do vencimento
        sem nenhum contato registrado é a pendência que custa dinheiro
        diretamente: quanto mais tempo passa, menor a chance de receber.
        """
        Move = self.env["account.move"].sudo()
        if "gz_followup_level_id" not in Move._fields:
            return None

        dominio = [
            ("company_id", "in", empresas),
            ("state", "=", "posted"),
            ("move_type", "=", "out_invoice"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "<", hoje - timedelta(days=DIAS_ATENCAO)),
            ("gz_followup_level_id", "=", False),
        ]
        registros = Move.search(dominio, order="invoice_date_due", limit=limite)
        total = Move.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "sem_cobranca",
            "titulo": _("Vencidas e nunca cobradas"),
            "explicacao": _(
                "Passaram do vencimento e não têm nenhum contato "
                "registrado na régua. É a pendência que custa dinheiro "
                "direto: quanto mais tempo passa, menor a chance de "
                "receber."),
            "quantidade": total,
            "acao": False,
            "itens": [self._gz_item(
                m, m.invoice_date_due or hoje, hoje,
                titulo=m.partner_id.display_name or _("(sem parceiro)"),
                detalhe=m.name or "",
                valor=abs(float(m.amount_residual or 0)),
            ) for m in registros],
        }

    def _gz_notas_canceladas(self, empresas, hoje, limite=10):
        """Nota cancelada na Receita depois de lançada no sistema.

        O lançamento continua lá, inflando despesa e crédito de imposto
        de uma operação que não existe mais. É o tipo de coisa que só
        aparece numa fiscalização.
        """
        Nota = self.env.get("gz.nfe.recebida")
        if Nota is None:
            return None
        Nota = Nota.sudo()

        dominio = [
            ("company_id", "in", empresas),
            ("cancelada_apos_lancamento", "=", True),
        ]
        registros = Nota.search(dominio, order="data_emissao", limit=limite)
        total = Nota.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "canceladas",
            "titulo": _("Notas canceladas após o lançamento"),
            "explicacao": _(
                "Canceladas na Receita depois de virarem fatura aqui. O "
                "lançamento continua inflando despesa de uma operação que "
                "não existe mais — e isso só aparece numa fiscalização."),
            "quantidade": total,
            "acao": "gz_importacao_mcp_notas.action_gz_nfe_recebida",
            "itens": [self._gz_item(
                n, n.data_emissao or hoje, hoje,
                titulo=n.emitente_nome or "",
                detalhe=n.numero or n.chave[:12],
                valor=abs(float(n.valor_total or 0)),
            ) for n in registros],
        }

    def _gz_contas_sem_extrato(self, empresas, hoje, limite=10):
        """Diários bancários sem extrato importado recentemente.

        Esta é a única pendência que detecta a AUSÊNCIA de trabalho, e
        por isso é a que nenhum sistema mostra: se um diário não recebe
        extrato há duas semanas, ninguém está conciliando aquela conta —
        e o saldo dela é ficção até alguém olhar.
        """
        Linha = self.env["account.bank.statement.line"].sudo()
        diarios = self.env["account.journal"].sudo().search([
            ("company_id", "in", empresas),
            ("type", "=", "bank"),
        ])
        if not diarios:
            return None

        atrasados = []
        for diario in diarios:
            ultima = Linha.search(
                [("journal_id", "=", diario.id)],
                order="date desc", limit=1)
            if not ultima:
                # NUNCA recebeu extrato. A versão anterior pulava, com a
                # justificativa de que o diário podia ser recém-criado —
                # e a justificativa vale só enquanto ele não movimenta.
                #
                # Diário que JÁ TEM lançamento e nunca teve extrato é o
                # PIOR caso da lista, e era o único que escapava dela: a
                # conta é usada, ninguém confere contra o banco, e nada
                # avisa.
                #
                # A distinção é entre "conta nova" e "conta que ninguém
                # concilia" — e quem responde é a existência de
                # movimento, não a de extrato.
                tem_movimento = self.env["account.move.line"].sudo(
                ).search_count([("journal_id", "=", diario.id)], limit=1)
                if tem_movimento:
                    atrasados.append((diario, False, 9999))
                continue
            dias = (hoje - ultima.date).days if ultima.date else 0
            if dias >= 14:
                atrasados.append((diario, ultima.date, dias))

        if not atrasados:
            return None

        atrasados.sort(key=lambda a: -a[2])
        return {
            "codigo": "sem_extrato",
            "titulo": _("Contas sem extrato recente"),
            "explicacao": _(
                "Sem extrato importado há duas semanas ou mais. Ninguém "
                "está conciliando essas contas, e o saldo contábil delas "
                "é ficção até alguém importar e conferir."),
            "quantidade": len(atrasados),
            "acao": "base_accounting_kit.import_bank_statement_view_action",
            "itens": [{
                "res_model": "account.journal",
                "res_id": diario.id,
                "titulo": diario.name,
                # `data` é False quando NUNCA houve extrato — e esse é o
                # caso mais grave, não o menos. Rótulo próprio para que a
                # tela não mostre uma data vazia sem explicação.
                "detalhe": (_("Último extrato em %s") % data.strftime("%d/%m/%Y")
                            if data else
                            _("Nunca teve extrato importado, e a conta já "
                              "tem lançamento.")),
                "data": data.strftime("%d/%m/%Y") if data else "",
                "dias": dias,
                "gravidade": ("critico" if dias >= 30
                              else "atencao"),
                "valor": 0.0,
            } for diario, data, dias in atrasados[:limite]],
        }

    def _gz_perda_provavel(self, empresas, hoje, limite=10):
        """A receber vencido há mais de 90 dias.

        Contabilmente já é perda provável, e exige decisão: cobrar por
        via judicial, negociar, ou provisionar. Deixar em aberto
        indefinidamente superestima o ativo — o balanço mostra um
        recebível que provavelmente não entra.
        """
        Linha = self.env["account.move.line"].sudo()
        dominio = [
            ("company_id", "in", empresas),
            ("parent_state", "=", "posted"),
            ("reconciled", "=", False),
            ("amount_residual", "!=", 0),
            ("account_id.account_type", "=", "asset_receivable"),
            ("date_maturity", "<", hoje - timedelta(days=90)),
        ]
        registros = Linha.search(dominio, order="date_maturity", limit=limite)
        total = Linha.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "perda_provavel",
            "titulo": _("A receber vencido há mais de 90 dias"),
            "explicacao": _(
                "Contabilmente já é perda provável. Exige decisão — "
                "cobrar por via judicial, negociar ou provisionar. "
                "Deixar em aberto superestima o ativo: o balanço mostra "
                "um recebível que provavelmente não entra."),
            "quantidade": total,
            "acao": False,
            "itens": [self._gz_item(
                l.move_id, l.date_maturity or hoje, hoje,
                titulo=l.partner_id.display_name or _("(sem parceiro)"),
                detalhe=l.move_id.name or "",
                valor=abs(float(l.amount_residual or 0)),
            ) for l in registros],
        }

    # ------------------------------------------------------------------
    # Montagem
    # ------------------------------------------------------------------
    def _gz_cheques_vencidos(self, empresas, hoje, limite=10):
        """Cheques cujo 'bom para' já passou e que não compensaram.

        É dinheiro que devia ter caído e não caiu — do lado recebido,
        pode ser cheque devolvido que ninguém tratou; do lado emitido, é
        obrigação que continua aberta com o portador achando que pagou.

        Os dois casos são silenciosos: o título já baixou, então nada no
        contas a receber ou a pagar aponta o problema. Só o saldo parado
        na conta transitória denuncia, e ninguém olha conta transitória
        por conta própria.

        Depende do `effective_date` do base_accounting_kit. Sem ele o
        bloco simplesmente não aparece — mesmo padrão das verificações
        plugáveis do fechamento.
        """
        Payment = self.env.get("account.payment")
        if Payment is None or "effective_date" not in Payment._fields:
            return None
        Payment = Payment.sudo()

        dominio = [
            ("company_id", "in", empresas),
            ("state", "=", "in_process"),
            ("effective_date", "!=", False),
            ("effective_date", "<", hoje),
        ]
        registros = Payment.search(dominio, order="effective_date", limit=limite)
        total = Payment.search_count(dominio)
        if not total:
            return None

        return {
            "codigo": "cheques_vencidos",
            "titulo": _("Cheques a compensar vencidos"),
            "explicacao": _(
                "O 'bom para' já passou e o extrato não confirmou. "
                "Recebido, pode ser devolução que ninguém tratou; "
                "emitido, é obrigação ainda aberta. Nos dois casos o "
                "título já baixou, então nada no contas a receber ou a "
                "pagar aponta — só o saldo parado na transitória."),
            "quantidade": total,
            "acao": "account.action_account_payments",
            "itens": [self._gz_item(
                p, p.effective_date, hoje,
                titulo=p.partner_id.display_name or _("(sem parceiro)"),
                detalhe=_("Cheque %(n)s — %(s)s") % {
                    "n": getattr(p, "check_number", "") or "s/nº",
                    "s": (_("recebido") if p.payment_type == "inbound"
                          else _("emitido")),
                },
                valor=abs(float(p.amount or 0)),
            ) for p in registros],
        }

    def _gz_item(self, registro, data, hoje, titulo, detalhe, valor):
        """Uma linha da fila, com o tempo parado.

        O tempo é o que distingue "em andamento" de "esquecido", e é a
        informação que o Odoo não mostra em lugar nenhum.
        """
        dias = (hoje - data).days if data else 0
        return {
            "res_model": registro._name,
            "res_id": registro.id,
            "titulo": titulo,
            "detalhe": detalhe,
            "data": data.strftime("%d/%m/%Y") if data else "",
            "dias": max(dias, 0),
            "gravidade": ("critico" if dias >= DIAS_CRITICO
                          else "atencao" if dias >= DIAS_ATENCAO
                          else "normal"),
            "valor": round(valor, 2),
        }

    def _gz_resumo(self, total, blocos):
        """Uma frase que diz se há trabalho e onde."""
        if not total:
            return _("Nada pendente. O financeiro está em dia.")

        maior = blocos[0]
        return _(
            "%(total)s pendência(s). A maior concentração está em "
            "%(bloco)s, com %(n)s."
        ) % {"total": total,
             "bloco": maior["titulo"].lower(),
             "n": maior["quantidade"]}
