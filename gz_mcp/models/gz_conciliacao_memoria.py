# -*- coding: utf-8 -*-
"""Memória de conciliação: aprender com o que já foi conciliado.

O problema
----------
``conciliar_sugerir`` pontua por valor, data, parceiro e referência — e
esquece tudo a cada chamada. Se "TARIFA PACOTE SERVICOS" foi conciliado
onze vezes contra a mesma conta de despesa, a décima segunda chega tão
crua quanto a primeira.

A irmã desta memória: ``gz.conta.memoria`` (``gz_conta_memoria.py``)
aprende parceiro → conta para FATURAS, onde o fornecedor é conhecido.
Aqui a chave é a assinatura do TEXTO do extrato, porque na linha do
banco muitas vezes não há parceiro nenhum — só "TAR PACOTE SERVICOS".
Dois modelos porque são duas chaves; a fronteira está documentada lá.

Os ``account.reconcile.model`` do Odoo resolvem parte disso, mas exigem
que alguém sente e cadastre a regra. Na prática ninguém cadastra: o
operador concilia no automático e a informação de que aquilo é sempre a
mesma coisa fica dispersa em centenas de lançamentos passados.

O que este modelo faz
---------------------
Guarda o par **assinatura do histórico → contrapartida escolhida**, com
contagem de ocorrências. Não substitui os reconcile models — eles
continuam tendo precedência, porque são declaração explícita de quem
opera, enquanto isto é inferência a partir de comportamento.

A assinatura
------------
Descrição de extrato tem parte estável e parte variável::

    TARIFA PACOTE SERVICOS 4471829     ← documento muda a cada mês
    PIX RECEBIDO JOAO DA SILVA 18/07   ← data muda

``_gz_assinatura`` extrai a parte estável: remove datas por padrão
(``18/07``, ``08/2026``), passa a maiúsculas sem acento, descarta tokens
puramente numéricos e códigos com quatro dígitos ou mais, e fica com os
seis primeiros tokens restantes.

Descartar todo token numérico é deliberado, e custou um ajuste: a
primeira versão mantinha números curtos, e "PIX JOAO 18/07" virava
"PIX JOAO 18" enquanto "PIX JOAO 22/08" virava "PIX JOAO 22". Duas
assinaturas para o mesmo pagamento recorrente — memória que nunca casa é
memória que não existe.

Três decisões de segurança
--------------------------
**Confiança mínima.** Uma conciliação não vira regra. Abaixo de
``MINIMO_OCORRENCIAS`` a memória existe mas não é sugerida — a primeira
vez pode ter sido erro do operador, e um erro repetido uma vez só não
distingue de acerto.

**Memória visível e editável.** Há tela, e a memória pode ser desativada
ou corrigida. Memória invisível que influencia sugestão é a pior
combinação possível: o operador vê a ferramenta recomendando algo e não
tem como descobrir por quê nem como corrigir.

**Nunca decide sozinha.** Alimenta a pontuação de ``conciliar_sugerir``,
que continua exigindo confirmação humana em ``conciliar_aplicar``. A
memória muda o que é sugerido primeiro, não o que é executado.
"""
import logging
import re
import unicodedata

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)

# Abaixo disto a memória é registrada mas não influencia a sugestão.
MINIMO_OCORRENCIAS = 3

# Tokens com esta quantidade de dígitos ou mais são partes variáveis:
# número de documento ou valor embutido em código (AB123456).
DIGITOS_VARIAVEIS = 4

# Datas em qualquer formato usual de extrato. Removidas ANTES de
# tokenizar: sem isto, "PIX JOAO 18/07" e "PIX JOAO 22/08" produziriam
# assinaturas diferentes ("...18" e "...22") e a memória jamais
# agruparia o que é o mesmo pagamento recorrente.
_RE_DATA = re.compile(
    r"\b\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?\b"
    r"|\b\d{2,4}[/.-]\d{1,2}[/.-]\d{1,2}\b"
)

# Quantos tokens estáveis formam a assinatura.
TOKENS_ASSINATURA = 6


def _sem_acento(texto):
    return "".join(
        c for c in unicodedata.normalize("NFD", texto or "")
        if unicodedata.category(c) != "Mn"
    )


class GzConciliacaoMemoria(models.Model):
    _name = "gz.conciliacao.memoria"
    _description = "Memória de conciliação bancária"
    _order = "ocorrencias desc, ultima_vez desc"
    _rec_name = "assinatura"

    assinatura = fields.Char(
        string="Padrão do histórico", required=True, index=True, readonly=True,
        help="Parte estável da descrição do extrato, com números de "
             "documento e datas removidos.")
    exemplo = fields.Char(
        string="Exemplo real", readonly=True,
        help="Uma descrição de extrato que gerou esta assinatura. Serve "
             "para conferir se o agrupamento faz sentido.")
    account_id = fields.Many2one(
        "account.account", string="Contrapartida", required=True,
        ondelete="cascade")
    partner_id = fields.Many2one(
        "res.partner", string="Parceiro", ondelete="set null",
        help="Em branco quando as conciliações deste padrão não tiveram "
             "parceiro consistente.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, index=True,
        default=lambda s: s.env.company, ondelete="cascade")
    ocorrencias = fields.Integer(
        string="Vezes", default=1, readonly=True,
        help="Quantas conciliações confirmaram esta associação.")
    valor_medio = fields.Monetary(
        string="Valor médio", currency_field="currency_id", readonly=True)
    currency_id = fields.Many2one(
        "res.currency", related="company_id.currency_id", readonly=True)
    ultima_vez = fields.Date(string="Última vez", readonly=True)
    ativo = fields.Boolean(
        string="Ativa", default=True,
        help="Desmarque para que este padrão deixe de influenciar as "
             "sugestões, sem apagar o histórico de aprendizado.")
    confiavel = fields.Boolean(
        string="Confiável", compute="_compute_confiavel", store=True,
        help="Atingiu o mínimo de ocorrências para ser sugerida.")
    origem = fields.Selection([
        ("uso", "Aprendida em uso"),
        ("historico", "Aprendida do histórico"),
        ("manual", "Cadastrada à mão"),
    ], string="Origem", default="uso", readonly=True)


    @api.depends("ocorrencias", "ativo")
    def _compute_confiavel(self):
        for rec in self:
            rec.confiavel = bool(
                rec.ativo and rec.ocorrencias >= MINIMO_OCORRENCIAS)

    @api.constrains("assinatura", "company_id", "account_id")
    def _check_unica(self):
        for rec in self:
            duplicada = self.search([
                ("id", "!=", rec.id),
                ("assinatura", "=", rec.assinatura),
                ("company_id", "=", rec.company_id.id),
                ("account_id", "=", rec.account_id.id),
            ], limit=1)
            if duplicada:
                raise ValidationError(_(
                    "Já existe memória para o padrão '%s' nesta conta e "
                    "empresa."
                ) % rec.assinatura)

    # ------------------------------------------------------------------
    # Assinatura
    # ------------------------------------------------------------------
    @api.model
    def _gz_assinatura(self, texto):
        """Parte estável da descrição do extrato.

        Devolve string vazia quando não sobra nada significativo — caso em
        que não há o que aprender, e o chamador deve simplesmente ignorar.
        """
        if not texto:
            return ""
        limpo = _sem_acento(str(texto)).upper()
        limpo = _RE_DATA.sub(" ", limpo)
        limpo = re.sub(r"[^A-Z0-9 ]+", " ", limpo)
        tokens = []
        for token in limpo.split():
            # Token só de dígitos é sempre parte variável em extrato:
            # número de documento, parcela, valor, resto de data. Manter
            # produziria uma assinatura por ocorrência, e memória que
            # nunca casa é memória que não existe.
            if token.isdigit():
                continue
            # Token que COMEÇA com dígito é quantidade com unidade:
            # "45,3L" vira "45" e "3L" depois da limpeza de pontuação; o
            # "45" some pela regra acima e o "3L" sobreviveria, criando
            # assinatura diferente a cada abastecimento.
            #
            # Descoberto ao rodar a suíte: "GASOLINA COMUM 45,3L" e
            # "GASOLINA COMUM 38,7L" produziam padrões distintos, e a
            # memória do posto nunca amadurecia.
            if token[0].isdigit():
                continue
            if sum(1 for c in token if c.isdigit()) >= DIGITOS_VARIAVEIS:
                continue  # código com número embutido: NF123456
            if len(token) <= 1:
                continue
            tokens.append(token)
            if len(tokens) >= TOKENS_ASSINATURA:
                break
        return " ".join(tokens)

    # ------------------------------------------------------------------
    # Registro
    # ------------------------------------------------------------------
    @api.model
    def gz_registrar(self, descricao, account, partner=None, valor=0.0,
                     company=None, origem="uso"):
        """Registra ou reforça uma associação padrão → contrapartida."""
        assinatura = self._gz_assinatura(descricao)
        if not assinatura or not account:
            return self.browse()

        company = company or self.env.company
        existente = self.sudo().search([
            ("assinatura", "=", assinatura),
            ("company_id", "=", company.id),
            ("account_id", "=", account.id),
        ], limit=1)

        hoje = fields.Date.context_today(self)
        if existente:
            n = existente.ocorrencias
            media = (existente.valor_medio * n + abs(valor)) / (n + 1)
            vals = {
                "ocorrencias": n + 1,
                "ultima_vez": hoje,
                "valor_medio": media,
            }
            # Parceiro só permanece enquanto for consistente. Padrão que
            # aparece com parceiros diferentes é padrão de despesa, não de
            # cliente específico — e sugerir o parceiro errado é pior que
            # não sugerir nenhum.
            if existente.partner_id and partner != existente.partner_id:
                vals["partner_id"] = False
            existente.sudo().write(vals)
            return existente

        return self.sudo().create({
            "assinatura": assinatura,
            "exemplo": (descricao or "")[:120],
            "account_id": account.id,
            "partner_id": partner.id if partner else False,
            "company_id": company.id,
            "ocorrencias": 1,
            "valor_medio": abs(valor),
            "ultima_vez": hoje,
            "origem": origem,
        })

    # ------------------------------------------------------------------
    # Consulta
    # ------------------------------------------------------------------
    @api.model
    def gz_consultar(self, descricao, company=None):
        """Memória confiável para esta descrição, ou recordset vazio."""
        assinatura = self._gz_assinatura(descricao)
        if not assinatura:
            return self.browse()
        return self.sudo().search([
            ("assinatura", "=", assinatura),
            ("company_id", "=", (company or self.env.company).id),
            ("confiavel", "=", True),
        ], order="ocorrencias desc", limit=1)

    # ------------------------------------------------------------------
    # Aprendizado retroativo
    # ------------------------------------------------------------------
    @api.model
    def gz_aprender_do_historico(self, meses=12, company=None):
        """Varre conciliações já feitas e monta a memória inicial.

        Existe porque memória que só aprende em uso leva meses para servir
        de alguma coisa. Uma base com um ano de extratos conciliados já
        contém o conhecimento — ele só está disperso.

        Considera apenas linhas de extrato **conciliadas** e cuja
        contrapartida é uma conta de resultado ou transitória: título de
        cliente e de fornecedor já são resolvidos pela pontuação normal, e
        aprendê-los criaria memória que aponta para uma conta genérica de
        recebíveis, o que não ajuda ninguém.
        """
        company = company or self.env.company
        limite = fields.Date.subtract(
            fields.Date.context_today(self), months=meses)

        linhas = self.env["account.bank.statement.line"].sudo().search([
            ("company_id", "=", company.id),
            ("is_reconciled", "=", True),
            ("date", ">=", limite),
        ])

        criadas, reforcadas, ignoradas = 0, 0, 0
        for linha in linhas:
            contrapartida = self._gz_contrapartida_de(linha)
            if not contrapartida:
                ignoradas += 1
                continue
            antes = self.sudo().search_count([
                ("assinatura", "=", self._gz_assinatura(linha.payment_ref)),
                ("company_id", "=", company.id),
                ("account_id", "=", contrapartida.id),
            ])
            registro = self.gz_registrar(
                linha.payment_ref, contrapartida,
                partner=linha.partner_id or None,
                valor=abs(float(linha.amount)),
                company=company, origem="historico",
            )
            if not registro:
                ignoradas += 1
            elif antes:
                reforcadas += 1
            else:
                criadas += 1

        _logger.info(
            "GZ memória: %s padrão(ões) novo(s), %s reforçado(s), "
            "%s linha(s) ignorada(s) em %s meses (empresa %s).",
            criadas, reforcadas, ignoradas, meses, company.name)
        return {
            "criadas": criadas,
            "reforcadas": reforcadas,
            "ignoradas": ignoradas,
            "linhas_analisadas": len(linhas),
        }

    @api.model
    def _gz_contrapartida_de(self, linha):
        """Conta de resultado ou transitória usada na conciliação da linha.

        Recordset vazio quando a contrapartida é conta de cliente ou
        fornecedor — nesse caso a conciliação foi contra um título, e a
        pontuação normal já resolve.
        """
        movimento = linha.move_id
        if not movimento:
            return self.env["account.account"]
        conta_banco = linha.journal_id.default_account_id
        candidatas = movimento.line_ids.filtered(
            lambda l: l.account_id
            and l.account_id != conta_banco
            and l.account_id.account_type not in (
                "asset_receivable", "liability_payable")
        )
        return candidatas[:1].account_id

    def action_aprender_do_historico(self):
        """Botão da tela: reconstrói a memória a partir dos últimos 12 meses."""
        resultado = self.gz_aprender_do_historico()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Aprendizado concluído"),
                "message": _(
                    "%(criadas)s padrão(ões) novo(s), %(reforcadas)s "
                    "reforçado(s), a partir de %(total)s linha(s) de "
                    "extrato conciliadas."
                ) % {
                    "criadas": resultado["criadas"],
                    "reforcadas": resultado["reforcadas"],
                    "total": resultado["linhas_analisadas"],
                },
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }


class AiToolMemoria(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("conciliacao_memoria")
    def _gz_conciliacao_memoria(self, params):
        """Consulta ou alimenta a memória de conciliação.

        Ação ``consultar`` (padrão) devolve os padrões conhecidos, com a
        contagem de ocorrências. Ação ``aprender`` varre o histórico
        conciliado e monta a memória — leitura pesada, escrita apenas na
        própria memória, nada é alterado na contabilidade.
        """
        Memoria = self._gz_env("gz.conciliacao.memoria", "read")
        acao = (params.get("acao") or "consultar").lower()

        if acao == "aprender":
            resultado = Memoria.gz_aprender_do_historico(
                meses=int(params.get("meses") or 12),
                company=self._gz_company(),
            )
            resultado["sucesso"] = True
            resultado["observacao"] = _(
                "Nada foi alterado na contabilidade. Só a memória foi "
                "preenchida, e ela influencia sugestões — nunca aplica "
                "conciliação sozinha.")
            return resultado

        dominio = [("company_id", "=", self._gz_company().id)]
        if params.get("descricao"):
            assinatura = Memoria._gz_assinatura(params["descricao"])
            dominio.append(("assinatura", "=", assinatura))
        if params.get("somente_confiaveis", True):
            dominio.append(("confiavel", "=", True))

        registros = Memoria.search(
            dominio, order="ocorrencias desc",
            limit=int(params.get("limite") or 30))

        return {
            "sucesso": True,
            "total": len(registros),
            "padroes": [{
                "id": r.id,
                "assinatura": r.assinatura,
                "exemplo": r.exemplo,
                "conta": r.account_id.display_name,
                "conta_id": r.account_id.id,
                "parceiro": r.partner_id.display_name or "",
                "ocorrencias": r.ocorrencias,
                "valor_medio": r.valor_medio,
                "ultima_vez": str(r.ultima_vez or ""),
                "origem": r.origem,
            } for r in registros],
            "observacao": _(
                "Padrões aprendidos do comportamento, não regras "
                "cadastradas. Servem para ordenar sugestões; a "
                "conciliação continua exigindo confirmação."),
        }
