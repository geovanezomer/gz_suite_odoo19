# -*- coding: utf-8 -*-
"""Regras de conciliação para os lançamentos bancários brasileiros.

O problema
----------
O ``account.reconcile.model`` do Odoo resolve exatamente o trabalho
repetitivo da conciliação: casa o texto do extrato com uma conta
contábil, e o lançamento sai pronto.

Ninguém cadastra. A tela tem match_label, match_amount, match_journal,
trigger, linhas com amount_type — e quem abre pela primeira vez fecha.

O que este assistente faz
-------------------------
Cadastra de uma vez as regras dos lançamentos que aparecem em todo
extrato brasileiro: tarifa, IOF, juros, PIX, TED, tributo. Cada uma com
o texto que os bancos usam de verdade.

O operador escolhe a conta contábil de cada natureza e confirma. O que
levaria uma tarde vira três minutos.

Por que só sugere e não aplica sozinho
--------------------------------------
As regras nascem com ``trigger='manual'``: elas APARECEM como sugestão
na tela de conciliação, mas não lançam nada sem alguém confirmar.

Automático seria tentador e errado. "TARIFA" no extrato pode ser a cesta
mensal ou uma cobrança indevida que alguém precisa contestar, e um
sistema que lança as duas do mesmo jeito esconde a segunda.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Os textos foram tirados de extratos reais: cada banco escreve de um
# jeito, e a regra precisa cobrir as variantes.
#
# A ordem importa — o Odoo aplica por sequence, e a primeira que casar
# vence. As mais específicas vêm antes: "TARIFA PIX" precisa ser
# avaliada antes de "PIX", senão cai na regra genérica.
REGRAS = [
    {
        "codigo": "tarifa",
        "nome": "Tarifa bancária",
        "texto": "TARIFA|TAR |CESTA|MANUTEN|PACOTE SERV|CED\\.|DEB\\.CTA",
        "conta_tipo": "expense",
        "conta_dica": "Despesas bancárias",
        "sequencia": 10,
        "explicacao": _(
            "Cesta de serviços, manutenção de conta, tarifa de TED. "
            "Aparece todo mês e sempre na mesma conta."),
    },
    {
        "codigo": "iof",
        "nome": "IOF",
        "texto": "IOF",
        "conta_tipo": "expense",
        "conta_dica": "Impostos e taxas",
        "sequencia": 20,
        "explicacao": _(
            "Imposto sobre operações financeiras. Separado da tarifa "
            "porque é tributo, e a apuração precisa distinguir."),
    },
    {
        "codigo": "juros",
        "nome": "Juros e encargos",
        "texto": "JUROS|ENCARGO|MULTA|MORA|CPMF",
        "conta_tipo": "expense",
        "conta_dica": "Despesas financeiras",
        "sequencia": 30,
        "explicacao": _(
            "Juros de cheque especial, encargos de atraso. Vale ter conta "
            "própria: é o custo do descasamento de caixa, e some no meio "
            "das despesas bancárias."),
    },
    {
        "codigo": "rendimento",
        "nome": "Rendimento de aplicação",
        "texto": "RENDIMENTO|REND\\.|APLICACAO AUTOMATICA|CDB|RESGATE AUTO",
        "conta_tipo": "income_other",
        "conta_dica": "Receitas financeiras",
        "sequencia": 40,
        "explicacao": _(
            "Rendimento de aplicação automática. É receita, e entra na "
            "apuração — deixar sem classificar subestima o resultado."),
    },
    {
        "codigo": "tributo",
        "nome": "Tributo federal (DARF/DAS)",
        "texto": "DARF|DAS |SIMPLES NACIONAL|GPS|FGTS|INSS",
        "conta_tipo": "liability_current",
        "conta_dica": "Tributos a recolher",
        "sequencia": 50,
        "explicacao": _(
            "Pagamento de guia. A contrapartida é a conta de tributos a "
            "recolher, não despesa — a despesa foi reconhecida quando o "
            "tributo foi apurado."),
    },
]


class GzRegrasConciliacao(models.TransientModel):
    _name = "gz.regras.conciliacao"
    _description = "Assistente de regras de conciliação"

    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda s: s.env.company, readonly=True)

    conta_tarifa_id = fields.Many2one(
        "account.account", string="Tarifas bancárias",
        domain="[('account_type', '=', 'expense'),"
               " ('company_ids', 'in', company_id)]",
        help="Cesta de serviços, manutenção, tarifa de TED.")
    conta_iof_id = fields.Many2one(
        "account.account", string="IOF",
        domain="[('account_type', '=', 'expense'),"
               " ('company_ids', 'in', company_id)]")
    conta_juros_id = fields.Many2one(
        "account.account", string="Juros e encargos",
        domain="[('account_type', '=', 'expense'),"
               " ('company_ids', 'in', company_id)]",
        help="Juros de cheque especial, multa por atraso.")
    conta_rendimento_id = fields.Many2one(
        "account.account", string="Rendimento de aplicação",
        domain="[('account_type', 'in', ('income', 'income_other')),"
               " ('company_ids', 'in', company_id)]")
    conta_tributo_id = fields.Many2one(
        "account.account", string="Tributos a recolher",
        domain="[('account_type', '=', 'liability_current'),"
               " ('company_ids', 'in', company_id)]",
        help="A contrapartida do pagamento de guia é o passivo, não "
             "despesa — esta já foi reconhecida na apuração.")

    diario_ids = fields.Many2many(
        "account.journal", string="Diários bancários",
        domain="[('type', 'in', ('bank', 'cash')),"
               " ('company_id', '=', company_id)]",
        help="Em branco, as regras valem para todos os diários.")

    previa = fields.Html(string="O que será criado", compute="_compute_previa")

    # ------------------------------------------------------------------
    # Prévia
    # ------------------------------------------------------------------
    @api.depends("conta_tarifa_id", "conta_iof_id", "conta_juros_id",
                 "conta_rendimento_id", "conta_tributo_id", "diario_ids")
    def _compute_previa(self):
        for wizard in self:
            wizard.previa = wizard._gz_texto_previa()

    def _gz_texto_previa(self):
        """Mostra o que vai acontecer antes de acontecer.

        Regra de conciliação atua em todo extrato importado depois. Criar
        cinco sem que ninguém veja o que são seria pedir para o operador
        descobrir na primeira conciliação estranha.
        """
        from markupsafe import Markup

        escolhidas = self._gz_regras_escolhidas()
        if not escolhidas:
            return Markup(
                '<p class="text-muted">Escolha ao menos uma conta acima. '
                'Cada conta escolhida vira uma regra que reconhece o '
                'lançamento no extrato e sugere a classificação.</p>')

        linhas = []
        for regra, conta in escolhidas:
            linhas.append(Markup(
                "<li><b>{nome}</b> → {conta}<br/>"
                "<small class='text-muted'>{explicacao}</small></li>"
            ).format(nome=regra["nome"],
                     conta=conta.display_name,
                     explicacao=regra["explicacao"]))

        alcance = (_("nos diários: %s") % ", ".join(
            self.diario_ids.mapped("name"))
            if self.diario_ids else _("em todos os diários bancários"))

        return Markup(
            "<p>Serão criadas <b>{n}</b> regra(s), {alcance}:</p>"
            "<ul>{linhas}</ul>"
            "<p class='text-muted'>As regras <b>sugerem</b> a "
            "classificação na tela de conciliação — não lançam nada "
            "sozinhas. Confirmar continua sendo decisão de quem "
            "concilia.</p>"
        ).format(n=len(escolhidas),
                 alcance=alcance,
                 linhas=Markup("").join(linhas))

    def _gz_regras_escolhidas(self):
        """Pares (regra, conta) das que o operador preencheu."""
        self.ensure_one()
        mapa = {
            "tarifa": self.conta_tarifa_id,
            "iof": self.conta_iof_id,
            "juros": self.conta_juros_id,
            "rendimento": self.conta_rendimento_id,
            "tributo": self.conta_tributo_id,
        }
        return [(r, mapa[r["codigo"]]) for r in REGRAS if mapa[r["codigo"]]]

    # ------------------------------------------------------------------
    # Criação
    # ------------------------------------------------------------------
    def action_criar(self):
        self.ensure_one()
        escolhidas = self._gz_regras_escolhidas()
        if not escolhidas:
            raise UserError(_(
                "Escolha ao menos uma conta contábil.\n\n"
                "Cada conta vira uma regra que reconhece o lançamento no "
                "extrato pelo texto e sugere a classificação."))

        Modelo = self.env["account.reconcile.model"]
        criadas, existentes = 0, []

        for regra, conta in escolhidas:
            nome = "%s (GZ)" % regra["nome"]
            ja_existe = Modelo.search([
                ("name", "=", nome),
                ("company_id", "=", self.company_id.id),
            ], limit=1)
            if ja_existe:
                existentes.append(regra["nome"])
                continue

            Modelo.create({
                "name": nome,
                "company_id": self.company_id.id,
                "sequence": regra["sequencia"],
                # 'manual': a regra SUGERE, não lança.
                #
                # Automático seria tentador e errado. "TARIFA" no extrato
                # pode ser a cesta mensal ou uma cobrança indevida que
                # alguém precisa contestar — e um sistema que lança as
                # duas do mesmo jeito esconde a segunda.
                "trigger": "manual",
                "match_label": "match_regex",
                "match_label_param": regra["texto"],
                "match_journal_ids": [(6, 0, self.diario_ids.ids)],
                "line_ids": [(0, 0, {
                    "account_id": conta.id,
                    "label": regra["nome"],
                    # percentage/100: a regra assume o valor inteiro da
                    # linha do extrato, que é o caso de tarifa e tributo.
                    "amount_type": "percentage",
                    "amount_string": "100",
                })],
            })
            criadas += 1

        mensagem = _("%s regra(s) criada(s).") % criadas
        if existentes:
            mensagem += _(
                "\n\nJá existiam e foram mantidas: %s."
            ) % ", ".join(existentes)
        mensagem += _(
            "\n\nAs regras aparecem como sugestão na conciliação "
            "bancária. Ajuste os textos em Contabilidade → Configuração "
            "→ Modelos de Conciliação se algum banco escrever diferente.")

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Regras de conciliação"),
                "message": mensagem,
                "type": "success",
                "sticky": True,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
