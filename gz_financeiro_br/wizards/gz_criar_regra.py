# -*- coding: utf-8 -*-
"""Criar regra de conciliação a partir da linha do extrato.

POR QUE ISTO
============
Temos 157 regras, e elas funcionam bem — tarifa, telefone, limpeza,
combustível casam sozinhos. Mas criar uma exige ir em Configuração,
achar o menu, entender `account.reconcile.model` e escrever expressão
regular.

Ninguém faz isso no meio da conciliação de sexta-feira. O resultado é
que a mesma linha é resolvida à mão todo mês.

O Xero resolveu com um "Create Rule" na própria tela: você resolve uma
linha e diz "toda vez que vier assim, faça isto". É o mesmo aqui.

O QUE MELHORA SOBRE O XERO
==========================
Três coisas:

* **O padrão vem pronto**, derivado das palavras estáveis do histórico
  — sem números, datas nem valores. O Xero pede que você digite o
  texto a procurar.

* **Diz quantas linhas casariam AGORA**, antes de salvar. É a
  diferença entre uma regra útil e uma que casa com meio extrato — foi
  exatamente o defeito do `va\\b` que saneamos.

* **Recusa padrão curto demais.** Menos de cinco letras casa com
  qualquer coisa, e regra ruim é pior que regra nenhuma: ela sugere
  errado com aparência de certeza.
"""
import re

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class GzCriarRegraWizard(models.TransientModel):
    _name = "gz.criar.regra.wizard"
    _description = "Criar regra de conciliação a partir da linha"

    line_id = fields.Many2one(
        "account.bank.statement.line", required=True, readonly=True)
    descricao = fields.Char(related="line_id.payment_ref", readonly=True)
    valor = fields.Monetary(related="line_id.amount", readonly=True)
    currency_id = fields.Many2one(related="line_id.currency_id")

    # B18 (09/10/2026): calculados a partir da linha. Antes vinham só do
    # `default_get` — o assistente aberto pela tela funcionava; criado por
    # código (MCP, automação, teste) com `line_id`, nascia sem padrão e
    # o `required` derrubava a criação.
    # Sem `required` no campo: calculado e armazenado, o valor só existe
    # DEPOIS do INSERT, e o NOT NULL do banco recusaria a criação. A
    # exigência fica na tela (required na view) e no `action_criar`.
    nome = fields.Char(string="Nome da regra",
                       compute="_compute_nome", store=True, readonly=False)
    padrao = fields.Char(
        string="Texto a procurar",
        compute="_compute_padrao", store=True, readonly=False,
        help="O que precisa aparecer no histórico do extrato para a "
             "regra valer. Já vem preenchido com a parte estável da "
             "descrição — sem números, datas nem valores.")
    account_id = fields.Many2one(
        "account.account", string="Lançar na conta", required=True,
        domain="[('company_ids', 'in', company_id)]")
    company_id = fields.Many2one(related="line_id.company_id")

    todas_empresas = fields.Boolean(
        string="Vale para as cinco empresas", default=True,
        help="A mesma tarifa bancária, o mesmo provedor de internet e o "
             "mesmo produto de limpeza aparecem no extrato de todas. "
             "Criar a regra uma vez por empresa é trabalho repetido — e "
             "quem esquece de uma fica com sugestão em quatro extratos "
             "e nada no quinto.")

    quantas_casam = fields.Integer(
        string="Linhas que esta regra pegaria", compute="_compute_quantas")
    aviso = fields.Char(compute="_compute_quantas")

    # ------------------------------------------------------------------
    @api.model
    def default_get(self, campos):
        vals = super().default_get(campos)
        lid = vals.get("line_id") or self.env.context.get("active_id")
        if not lid:
            return vals
        linha = self.env["account.bank.statement.line"].browse(lid)
        vals["line_id"] = linha.id
        # Padrão e nome: `_compute_padrao`, a partir da linha.
        # Se o operador já escolheu a conta no wizard de conciliação,
        # ela vem junto — a regra nasce do que ele acabou de decidir.
        if self.env.context.get("gz_conta_sugerida"):
            vals["account_id"] = self.env.context["gz_conta_sugerida"]
        return vals

    @api.depends("line_id")
    def _compute_padrao(self):
        for w in self:
            w.padrao = (self._gz_padrao_da_linha(w.line_id)
                        if w.line_id else False)

    @api.depends("padrao")
    def _compute_nome(self):
        for w in self:
            w.nome = (w.padrao or "").title()[:60] or False

    @api.model
    def _gz_padrao_da_linha(self, linha):
        """O padrão pronto, derivado pelo mesmo método que a ferramenta
        MCP usa — um lugar só decide o que é "parte estável"."""
        texto = linha.payment_ref or ""
        if "ai.tool" in self.env:
            try:
                return self.env["ai.tool"].sudo()._gz_padrao_da_descricao(
                    texto)
            except Exception:  # noqa: BLE001
                return texto[:30]
        return texto[:30]

    @api.depends("padrao", "todas_empresas", "line_id")
    def _compute_quantas(self):
        """Quantas linhas PENDENTES esta regra pegaria hoje.

        É o número que separa regra útil de regra que casa com meio
        extrato. Sem ele, `va\\b` parecia razoável — e classificou
        quatro salários como vale-refeição.
        """
        Linha = self.env["account.bank.statement.line"].sudo()
        for w in self:
            w.quantas_casam = 0
            w.aviso = ""
            if not w.padrao or len(w.padrao.strip()) < 5:
                w.aviso = _("Texto curto demais — vai casar com quase "
                            "tudo.")
                continue
            base = [("is_reconciled", "=", False)]
            if not w.todas_empresas and w.line_id:
                base.append(("company_id", "=", w.line_id.company_id.id))
            dominio = base + [("payment_ref", "ilike", w.padrao)]

            # Uma consulta, não duas. `total` e `pendentes` eram a
            # MESMA busca com nomes diferentes — trabalho duplicado, e
            # código que engana quem lê depois.
            pendentes = Linha.search_count(dominio)
            w.quantas_casam = pendentes

            # O universo tem que ter o MESMO recorte de empresa.
            #
            # Antes o `geral` contava as pendentes das cinco enquanto o
            # `pendentes` podia estar filtrado por uma: uma regra que
            # pega metade de um extrato aparecia como 10%, e o aviso
            # nunca disparava justamente no caso que ele existe para
            # pegar.
            geral = Linha.search_count(base)
            if geral and pendentes / geral > 0.30:
                w.aviso = _(
                    "Atenção: pegaria %(n)s de %(t)s linhas pendentes "
                    "(%(p).0f%%). Regra que casa com um terço do "
                    "extrato não é regra — é adivinhação. Torne o texto "
                    "mais específico."
                ) % {"n": pendentes, "t": geral,
                     "p": 100.0 * pendentes / geral}

    # ------------------------------------------------------------------
    def action_criar(self):
        self.ensure_one()
        padrao = (self.padrao or "").strip()
        if not (self.nome or "").strip():
            self.nome = padrao.title()[:60]
        if len(padrao) < 5:
            raise UserError(_(
                "O texto a procurar tem menos de cinco letras.\n\n"
                "Um padrão curto casa com palavras que não têm nada a "
                "ver: 'VA' casa com GEOVANNA, SILVA e NOVA. Foi assim "
                "que quatro salários viraram vale-refeição.\n\n"
                "Use algo que identifique o lançamento — o nome do "
                "fornecedor, por exemplo."))

        Modelo = self.env["account.reconcile.model"].sudo()
        empresas = (self.env["res.company"].sudo().search([])
                    if self.todas_empresas else self.line_id.company_id)

        criadas = self.env["account.reconcile.model"].sudo().browse()
        for empresa in empresas:
            conta = self._gz_conta_na_empresa(empresa)
            if not conta:
                continue
            # Nome OU padrão já existente: pula.
            #
            # Checar só o nome deixava passar duas regras com o mesmo
            # texto e nomes diferentes — elas competem, e a de sequência
            # menor vence em silêncio. O operador cria a segunda, não vê
            # efeito, e cria uma terceira.
            expressao = "(?i)%s" % re.escape(padrao)
            if Modelo.with_context(active_test=False).search_count([
                    "|", ("name", "=", self.nome),
                    ("match_label_param", "=", expressao),
                    ("company_id", "=", empresa.id)]):
                continue
            criadas |= Modelo.with_company(empresa).create({
                "name": self.nome,
                "company_id": empresa.id,
                # `match_regex` e não `contains`: é o que as 157 regras
                # da base usam, e é o que aceita o `(?i)` que torna a
                # busca indiferente a maiúsculas.
                #
                # O texto do operador é ESCAPADO antes de virar regex —
                # se alguém digitar "R$ 1.500 (taxa)", os parênteses e
                # o ponto seriam metacaracteres e a regra casaria com
                # coisa nenhuma, ou com tudo.
                #
                # Sem `rule_type`: o campo NÃO EXISTE no Odoo 19,
                # confirmado por model_schema antes de escrever.
                "match_label": "match_regex",
                "match_label_param": expressao,
                "sequence": 20,
                "line_ids": [(0, 0, {
                    "account_id": conta.id,
                    "label": self.nome,
                    "amount_type": "percentage",
                    "amount_string": "100",
                })],
            })

        if not criadas:
            raise UserError(_(
                "A regra não foi criada.\n\n"
                "Ou já existe uma com este nome, ou a conta escolhida "
                "não existe nas outras empresas. Desmarque 'vale para "
                "as cinco' para criar só nesta."))

        # `padrao` vem da DESCRIÇÃO DO EXTRATO — quem escreve é o
        # banco, e banco escreve o que quer. `Markup(...) % x` escapa
        # o argumento e mantém a tag nossa (09/09/2026).
        self.line_id.message_post(body=Markup(_(
            "Regra <b>%(n)s</b> criada a partir desta linha, em "
            "%(q)s empresa(s). Da próxima vez que aparecer "
            "\"%(p)s\", a sugestão vem pronta."
        )) % {"n": self.nome, "q": len(criadas), "p": padrao})

        # Recalcula as sugestões das linhas que a regra nova alcança —
        # o ganho é imediato, não só na próxima importação.
        alcancadas = self.env["account.bank.statement.line"].sudo().search([
            ("payment_ref", "ilike", padrao),
            ("is_reconciled", "=", False),
        ], limit=200)
        if hasattr(alcancadas, "gz_calcular_sugestao"):
            alcancadas.gz_calcular_sugestao()

        return {"type": "ir.actions.act_window_close"}

    def _gz_conta_na_empresa(self, empresa):
        """A mesma conta, na empresa indicada.

        O plano é compartilhado, mas `code` é por empresa no Odoo 19 —
        buscar pelo código é o que acha a equivalente. Se não existir,
        a regra não é criada ali, em silêncio: melhor faltar uma regra
        que ter uma apontando para conta errada.
        """
        Conta = self.env["account.account"].sudo().with_company(empresa)
        if self.account_id.company_ids and empresa in self.account_id.company_ids:
            return self.account_id
        return Conta.search([("code", "=", self.account_id.code)], limit=1)
