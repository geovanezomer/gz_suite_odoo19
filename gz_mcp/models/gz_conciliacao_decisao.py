# -*- coding: utf-8 -*-
"""Trilha das decisões de conciliação.

A lacuna que fecha
------------------
O portfólio tem três memórias que aprendem — conciliação, conta contábil
e distribuição analítica — e **nenhuma sabia se acertava**. Uma memória
que aprendeu errado se reforça sozinha, e não havia número para provar
que o sistema ajuda.

Cada decisão passa a virar um registro: o que o sistema sugeriu, o que o
operador fez, e se as duas coisas coincidiram.

Três usos, e o terceiro justifica o resto
-----------------------------------------
**Medir.** Taxa de aceitação por período, por diário, por parceiro. Se a
sugestão é aceita em 80% dos casos, ela poupa trabalho; se em 30%, está
atrapalhando e é melhor desligar.

**Explicar.** "Por que este lançamento foi para esta conta?" — pergunta
que aparece meses depois, numa conferência.

**Alimentar.** O sinal de histórico da pontuação lê daqui. Parceiro
conciliado cinco vezes nos últimos noventa dias vale mais que um
conciliado uma vez — e isso só é possível com o registro.

Técnica trazida do estudo do ``eh_account_reconcile_pro``, que usa a
mesma ideia para o seu motor de sugestão.

Por que não basta o chatter
---------------------------
O chatter registra que houve conciliação, em texto livre. Não dá para
perguntar "qual a taxa de aceitação deste mês" a partir dele.
"""
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class GzConciliacaoDecisao(models.Model):
    _name = "gz.conciliacao.decisao"
    _description = "Decisão de conciliação"
    _order = "decidido_em desc, id desc"
    _rec_name = "display_name"

    # ------------------------------------------------------------------
    # O que foi conciliado
    # ------------------------------------------------------------------
    statement_line_id = fields.Many2one(
        "account.bank.statement.line", string="Linha do extrato",
        ondelete="set null", index=True,
        help="Pode ficar vazio se a linha for excluída depois. O registro "
             "da decisão sobrevive — é ele que sustenta a medição.")
    descricao = fields.Char(
        string="Histórico", readonly=True,
        help="Texto da linha no momento da decisão. Guardado aqui e não "
             "lido da linha porque o extrato pode ser reimportado.")
    assinatura = fields.Char(
        string="Assinatura", index=True, readonly=True,
        help="Padrão normalizado do histórico, o mesmo da memória de "
             "conciliação — permite agrupar decisões da mesma natureza.")
    valor = fields.Monetary(
        string="Valor", readonly=True, currency_field="currency_id")

    move_line_id = fields.Many2one(
        "account.move.line", string="Título conciliado",
        ondelete="set null", index=True)
    account_id = fields.Many2one(
        "account.account", string="Conta", ondelete="set null")
    partner_id = fields.Many2one(
        "res.partner", string="Parceiro", ondelete="set null", index=True)

    # ------------------------------------------------------------------
    # O que o sistema achou
    # ------------------------------------------------------------------
    origem = fields.Selection([
        ("regra", "Regra cadastrada"),
        ("memoria", "Memória do histórico"),
        ("pontuacao", "Semelhança"),
        ("manual", "Escolha do operador"),
    ], string="Veio de", required=True, index=True,
        help="Qual camada produziu a decisão. Regra é conhecimento "
             "explícito, memória é padrão observado, semelhança é "
             "inferência, manual é quando nada foi sugerido.")
    pontuacao = fields.Float(
        string="Confiança", readonly=True,
        help="0 a 1. Vazio quando a decisão não veio de pontuação.")
    detalhamento = fields.Char(
        string="Sinais", readonly=True,
        help="Peso de cada sinal na pontuação, para auditar por que o "
             "sistema confiou.")

    sugeriu = fields.Many2one(
        "account.move.line", string="Sugestão do sistema",
        ondelete="set null",
        help="O que o sistema apontou como mais provável. Diferente do "
             "conciliado significa que o operador corrigiu.")
    aceita = fields.Boolean(
        string="Sugestão aceita", readonly=True, index=True,
        help="Verdadeiro quando o operador aplicou o que foi sugerido. É "
             "a medida de acerto do sistema.")
    corrigida = fields.Boolean(
        string="Corrigida pelo operador", compute="_compute_corrigida",
        store=True,
        help="Houve sugestão e o operador escolheu outra coisa. É o sinal "
             "mais valioso da trilha: mostra ONDE o sistema erra.")

    # ------------------------------------------------------------------
    # Quem e quando
    # ------------------------------------------------------------------
    decidido_por = fields.Many2one(
        "res.users", string="Decidido por", readonly=True,
        default=lambda s: s.env.user, index=True)
    decidido_em = fields.Datetime(
        string="Decidido em", readonly=True,
        default=fields.Datetime.now, index=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, index=True,
        default=lambda s: s.env.company, ondelete="cascade")
    currency_id = fields.Many2one(
        "res.currency", related="company_id.currency_id", readonly=True)
    display_name = fields.Char(compute="_compute_display_name", store=False)

    @api.depends("sugeriu", "move_line_id", "aceita")
    def _compute_corrigida(self):
        for rec in self:
            rec.corrigida = bool(
                rec.sugeriu and rec.move_line_id
                and rec.sugeriu != rec.move_line_id)

    @api.depends("descricao", "origem", "aceita")
    def _compute_display_name(self):
        rotulos = dict(self._fields["origem"].selection)
        for rec in self:
            rec.display_name = "%s — %s%s" % (
                (rec.descricao or "?")[:40],
                rotulos.get(rec.origem, rec.origem),
                _(" (corrigida)") if rec.corrigida else "")

    # ------------------------------------------------------------------
    # Registro
    # ------------------------------------------------------------------
    @api.model
    def gz_registrar(self, linha, move_line=None, account=None,
                     origem="manual", pontuacao=0.0, detalhamento=None,
                     sugerido=None):
        """Registra uma decisão de conciliação.

        Falha em silêncio por desenho: a trilha é observação, e um erro
        ao gravá-la não pode desfazer uma conciliação já aplicada. O
        problema vai para o log, onde é visível sem ser destrutivo.
        """
        try:
            # Modelo do próprio módulo desde a consolidação: o env.get
            # com fallback para "" era plugabilidade obsoleta.
            assinatura = self.env["gz.conciliacao.memoria"]._gz_assinatura(
                linha.payment_ref)
            return self.sudo().create({
                "statement_line_id": linha.id,
                "descricao": (linha.payment_ref or "")[:200],
                "assinatura": assinatura,
                "valor": abs(float(linha.amount or 0)),
                "move_line_id": move_line.id if move_line else False,
                "account_id": (
                    account.id if account
                    else (move_line.account_id.id if move_line else False)),
                "partner_id": (
                    move_line.partner_id.id if move_line
                    else (linha.partner_id.id if linha.partner_id else False)),
                "origem": origem,
                "pontuacao": pontuacao or 0.0,
                "detalhamento": (detalhamento or "")[:200],
                "sugeriu": sugerido.id if sugerido else False,
                "aceita": bool(
                    sugerido and move_line and sugerido == move_line),
                "company_id": linha.company_id.id,
            })
        except Exception as exc:  # noqa: BLE001
            _logger.warning(
                "GZ conciliação: falha ao registrar a decisão — %s", exc)
            return self.browse()

    # ------------------------------------------------------------------
    # Medição
    # ------------------------------------------------------------------
    @api.model
    def gz_taxa_de_acerto(self, dias=90, company=None):
        """Quanto das sugestões o operador aceita.

        É o número que responde se o sistema ajuda. Abaixo de 50%, a
        sugestão está atrapalhando mais que ajudando — e vale mais
        desligá-la que continuar tratando o sintoma.
        """
        company = company or self.env.company
        limite = fields.Date.subtract(
            fields.Date.context_today(self), days=dias)

        base = [
            ("company_id", "=", company.id),
            ("decidido_em", ">=", limite),
        ]
        com_sugestao = self.sudo().search(base + [("sugeriu", "!=", False)])
        if not com_sugestao:
            return {
                "total": 0,
                "com_sugestao": 0,
                "aceitas": 0,
                "corrigidas": 0,
                "taxa": 0.0,
                "observacao": _(
                    "Ainda não há decisões com sugestão no período — a "
                    "taxa aparece depois das primeiras conciliações."),
            }

        aceitas = len(com_sugestao.filtered("aceita"))
        corrigidas = len(com_sugestao.filtered("corrigida"))
        taxa = round(aceitas / len(com_sugestao) * 100.0, 1)

        if taxa >= 80:
            leitura = _("A sugestão acerta na maioria dos casos.")
        elif taxa >= 50:
            leitura = _(
                "A sugestão acerta mais do que erra, mas há margem — vale "
                "olhar as corrigidas para ver onde ela falha.")
        else:
            leitura = _(
                "A sugestão erra mais do que acerta. Confira as decisões "
                "corrigidas: pode haver regra faltando ou memória "
                "aprendida de um caso atípico.")

        return {
            "total": self.sudo().search_count(base),
            "com_sugestao": len(com_sugestao),
            "aceitas": aceitas,
            "corrigidas": corrigidas,
            "taxa": taxa,
            "observacao": leitura,
        }

    @api.model
    def gz_onde_erra(self, dias=90, limite=10, company=None):
        """Os padrões em que a sugestão mais é corrigida.

        Serve para agir: assinatura que aparece muito aqui costuma ser
        caso de cadastrar uma regra em vez de deixar o sistema adivinhar.
        """
        company = company or self.env.company
        desde = fields.Date.subtract(
            fields.Date.context_today(self), days=dias)
        corrigidas = self.sudo().search([
            ("company_id", "=", company.id),
            ("decidido_em", ">=", desde),
            ("corrigida", "=", True),
        ])

        por_assinatura = {}
        for decisao in corrigidas:
            chave = decisao.assinatura or decisao.descricao or "?"
            item = por_assinatura.setdefault(chave, {
                "assinatura": chave,
                "vezes": 0,
                "exemplo": decisao.descricao or "",
                "conta_escolhida": "",
            })
            item["vezes"] += 1
            if decisao.account_id:
                item["conta_escolhida"] = decisao.account_id.display_name

        ordenado = sorted(
            por_assinatura.values(), key=lambda i: -i["vezes"])[:limite]
        return {
            "periodo_dias": dias,
            "total_corrigidas": len(corrigidas),
            "padroes": ordenado,
            "orientacao": _(
                "Padrão que aparece muitas vezes aqui costuma ser caso de "
                "cadastrar uma regra de conciliação — conhecimento "
                "explícito vale mais que inferência repetida."),
        }
