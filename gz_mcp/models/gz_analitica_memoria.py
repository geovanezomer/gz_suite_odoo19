# -*- coding: utf-8 -*-
"""Memória de distribuição analítica: aprender o que é reembolsável.

Por que isto vem antes do relatório
-----------------------------------
A prestação de contas depende de cada despesa carregar a conta analítica
da cooperativa. Marcar no lançamento é o desenho certo — resolve na
origem, e é o que a discussão concluiu.

Só que "marcar no lançamento" sem memória significa decidir em cada uma
das ~94 notas do mês. Isso troca planilha de Excel por cliques no Odoo,
e o ganho some.

Com memória: o posto de combustível marcado como reembolsável três vezes
passa a vir marcado. Decide-se nas primeiras e confirma-se nas demais.

O silêncio também é aprendizado
-------------------------------
O fornecedor do buffet da festa nunca é reembolsável. Depois de três
notas lançadas **sem** analítica, a memória registra isso — e passa a não
sugerir nada para ele, em vez de deixar o operador na dúvida a cada vez.

Registrar a ausência é tão informativo quanto registrar a presença, e é o
que impede a memória de sugerir reembolso para tudo só porque a maioria é
reembolsável.

Distribuição, não conta
-----------------------
O campo aprendido é ``analytic_distribution`` — o JSON do Odoo, no formato
``{"id_da_conta": percentual}``. Guardar só a conta perderia o rateio, e
rateio é justamente o caso que justifica usar analítica em vez de tag:
uma nota de combustível 70% do carro da cooperativa e 30% do particular.
"""
import json
import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

# Mesmo critério das outras memórias: uma classificação não vira regra.
MINIMO_OCORRENCIAS = 3

# Acima disto, o padrão do fornecedor é considerado estável. Abaixo, ele
# aparece como "sem padrão" e o operador decide — que é o correto para
# fornecedor cujas notas ora são reembolsáveis, ora não.
PREDOMINANCIA_MINIMA = 0.7


class GzAnaliticaMemoria(models.Model):
    _name = "gz.analitica.memoria"
    _description = "Memória de distribuição analítica"
    _order = "ocorrencias desc, ultima_vez desc"
    _rec_name = "display_name"

    partner_id = fields.Many2one(
        "res.partner", string="Fornecedor", required=True, index=True,
        ondelete="cascade")
    padrao_item = fields.Char(
        string="Padrão do item", index=True, readonly=True,
        help="Parte estável da descrição, sem números e datas. Em branco, "
             "a memória vale para o fornecedor inteiro.")
    exemplo = fields.Char(string="Exemplo real", readonly=True)

    distribuicao = fields.Char(
        string="Distribuição", readonly=True,
        help="JSON no formato do Odoo: {\"id_da_conta\": percentual}. "
             "Vazio significa que o fornecedor costuma ser lançado SEM "
             "analítica — o que também é informação.")
    sem_analitica = fields.Boolean(
        string="Costuma ficar sem analítica", readonly=True,
        help="Verdadeiro quando o padrão observado é o lançamento sem "
             "distribuição. Registrar a ausência evita sugerir reembolso "
             "para fornecedor que nunca é reembolsável.")
    resumo = fields.Char(
        string="Contas", compute="_compute_resumo",
        help="Leitura humana da distribuição.")

    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, index=True,
        default=lambda s: s.env.company, ondelete="cascade")
    ocorrencias = fields.Integer(string="Vezes", default=1, readonly=True)
    ultima_vez = fields.Date(string="Última vez", readonly=True)
    ativo = fields.Boolean(
        string="Ativa", default=True,
        help="Desmarque para que este padrão deixe de ser sugerido, sem "
             "apagar o histórico de aprendizado.")
    confiavel = fields.Boolean(
        string="Confiável", compute="_compute_confiavel", store=True)
    origem = fields.Selection([
        ("uso", "Aprendida em uso"),
        ("historico", "Aprendida do histórico"),
        ("manual", "Cadastrada à mão"),
    ], string="Origem", default="uso", readonly=True)
    display_name = fields.Char(compute="_compute_display_name", store=False)

    @api.depends("ocorrencias", "ativo")
    def _compute_confiavel(self):
        for rec in self:
            rec.confiavel = bool(
                rec.ativo and rec.ocorrencias >= MINIMO_OCORRENCIAS)

    @api.depends("distribuicao", "sem_analitica")
    def _compute_resumo(self):
        Analitica = self.env["account.analytic.account"]
        for rec in self:
            if rec.sem_analitica:
                rec.resumo = _("(sem analítica)")
                continue
            partes = []
            for conta_id, pct in (rec._distribuicao_dict() or {}).items():
                conta = Analitica.browse(int(conta_id)).exists()
                partes.append("%s %.0f%%" % (
                    conta.display_name if conta else conta_id, pct))
            rec.resumo = ", ".join(partes) or "—"

    @api.depends("partner_id", "padrao_item", "resumo")
    def _compute_display_name(self):
        for rec in self:
            alvo = rec.padrao_item or _("(todo o fornecedor)")
            rec.display_name = "%s — %s → %s" % (
                rec.partner_id.display_name or "?", alvo, rec.resumo or "—")

    @api.constrains("partner_id", "padrao_item", "distribuicao", "company_id")
    def _check_unica(self):
        for rec in self:
            if self.search_count([
                ("id", "!=", rec.id),
                ("partner_id", "=", rec.partner_id.id),
                ("padrao_item", "=", rec.padrao_item or False),
                ("distribuicao", "=", rec.distribuicao or False),
                ("company_id", "=", rec.company_id.id),
            ]):
                raise ValidationError(_(
                    "Já existe memória com esta distribuição para "
                    "%(parceiro)s / %(item)s."
                ) % {"parceiro": rec.partner_id.display_name,
                     "item": rec.padrao_item or _("todo o fornecedor")})

    def _distribuicao_dict(self):
        self.ensure_one()
        if not self.distribuicao:
            return {}
        try:
            return json.loads(self.distribuicao)
        except (ValueError, TypeError):
            _logger.warning(
                "GZ analítica: distribuição inválida no registro %s.", self.id)
            return {}

    # ------------------------------------------------------------------
    # Normalização
    # ------------------------------------------------------------------
    @api.model
    def _gz_padrao_item(self, descricao):
        """Reaproveita a assinatura da memória de conciliação.

        Mesma razão de sempre: o problema é o mesmo — separar o que se
        repete do que varia a cada documento — e duas normalizações
        divergiriam com o tempo.
        """
        return self.env["gz.conciliacao.memoria"]._gz_assinatura(descricao)

    @api.model
    def _normalizar_distribuicao(self, distribuicao):
        """Chave em texto, valor em float, ordenado.

        O Odoo grava ``analytic_distribution`` com chaves em texto, mas
        aceita inteiro em alguns caminhos. Normalizar garante que a mesma
        distribuição produza sempre o mesmo JSON — senão o mesmo padrão
        criaria registros distintos e a contagem nunca amadureceria.
        """
        if not distribuicao:
            return ""
        limpa = {
            str(k): round(float(v), 2)
            for k, v in distribuicao.items() if float(v or 0) > 0
        }
        if not limpa:
            return ""
        return json.dumps(dict(sorted(limpa.items())))

    # ------------------------------------------------------------------
    # Registro
    # ------------------------------------------------------------------
    @api.model
    def gz_registrar(self, partner, distribuicao, descricao=None,
                     company=None, origem="uso"):
        """Registra ou reforça um padrão de distribuição.

        ``distribuicao`` vazia é registrada como ``sem_analitica=True`` —
        ver docstring do módulo.
        """
        if not partner:
            return self.browse()
        company = company or self.env.company
        hoje = fields.Date.context_today(self)
        texto = self._normalizar_distribuicao(distribuicao)
        padrao = self._gz_padrao_item(descricao)

        registros = self.browse()
        for alvo in ({padrao, False} if padrao else {False}):
            registros |= self._gz_reforcar(
                partner, texto, alvo, descricao, company, hoje, origem)
        return registros

    @api.model
    def _gz_reforcar(self, partner, texto, padrao, descricao, company,
                     hoje, origem):
        dominio = [
            ("partner_id", "=", partner.id),
            ("padrao_item", "=", padrao or False),
            ("distribuicao", "=", texto or False),
            ("company_id", "=", company.id),
        ]
        existente = self.sudo().search(dominio, limit=1)
        if existente:
            existente.sudo().write({
                "ocorrencias": existente.ocorrencias + 1,
                "ultima_vez": hoje,
            })
            return existente
        return self.sudo().create({
            "partner_id": partner.id,
            "padrao_item": padrao or False,
            "exemplo": (descricao or "")[:120],
            "distribuicao": texto or False,
            "sem_analitica": not texto,
            "company_id": company.id,
            "ocorrencias": 1,
            "ultima_vez": hoje,
            "origem": origem,
        })

    # ------------------------------------------------------------------
    # Consulta
    # ------------------------------------------------------------------
    @api.model
    def gz_sugerir(self, partner, descricao=None, company=None):
        """Distribuição analítica sugerida para este fornecedor e item.

        :returns: ``{}`` sem histórico suficiente; ou dicionário com
            ``distribuicao`` (pronta para gravar em
            ``analytic_distribution``), ``razao`` e ``nivel``.

        Fornecedor sem padrão predominante devolve ``indefinido`` com as
        alternativas — é o caso do posto que às vezes abastece o carro da
        cooperativa e às vezes o particular, e aí quem decide é gente.
        """
        if not partner:
            return {}
        company = company or self.env.company
        base = [
            ("partner_id", "=", partner.id),
            ("company_id", "=", company.id),
            ("confiavel", "=", True),
        ]

        padrao = self._gz_padrao_item(descricao)
        if padrao:
            especificos = self.sudo().search(
                base + [("padrao_item", "=", padrao)],
                order="ocorrencias desc")
            resposta = self._decidir(especificos, "item", padrao)
            if resposta:
                return resposta

        gerais = self.sudo().search(
            base + [("padrao_item", "=", False)], order="ocorrencias desc")
        return self._decidir(gerais, "fornecedor", None) or {}

    @api.model
    def _decidir(self, registros, nivel, padrao):
        if not registros:
            return {}
        total = sum(registros.mapped("ocorrencias"))
        principal = registros[0]
        if total and (principal.ocorrencias / total) < PREDOMINANCIA_MINIMA:
            return {
                "indefinido": True,
                "razao": _(
                    "Este fornecedor aparece com %(n)s padrões diferentes de "
                    "rateio. Escolha conforme o caso — e a escolha passa a "
                    "ser aprendida."
                ) % {"n": len(registros)},
                "alternativas": [{
                    "distribuicao": r._distribuicao_dict(),
                    "resumo": r.resumo,
                    "ocorrencias": r.ocorrencias,
                } for r in registros[:5]],
            }

        if principal.sem_analitica:
            # Informação útil: o operador não precisa procurar a analítica
            # certa para um fornecedor que nunca é reembolsável.
            return {
                "sem_analitica": True,
                "distribuicao": {},
                "nivel": nivel,
                "razao": _(
                    "%(n)s de %(total)s lançamento(s) deste fornecedor "
                    "ficaram sem analítica — não costuma ser reembolsável."
                ) % {"n": principal.ocorrencias, "total": total},
            }

        return {
            "id": principal.id,
            "distribuicao": principal._distribuicao_dict(),
            "resumo": principal.resumo,
            "ocorrencias": principal.ocorrencias,
            "nivel": nivel,
            "razao": _(
                "%(n)s de %(total)s lançamento(s) deste fornecedor%(item)s "
                "foram rateados como %(resumo)s."
            ) % {
                "n": principal.ocorrencias, "total": total,
                "item": (_(' com a descrição "%s"') % padrao) if padrao else "",
                "resumo": principal.resumo,
            },
            "observacao": _(
                "Sugestão do histórico, não regra cadastrada. Confirme — a "
                "correção também é aprendida."),
        }

    # ------------------------------------------------------------------
    # Aprendizado retroativo
    # ------------------------------------------------------------------
    @api.model
    def gz_aprender_do_historico(self, meses=12, company=None):
        """Monta a memória a partir das faturas de fornecedor já postadas.

        Inclui as linhas **sem** analítica: é assim que o sistema aprende
        quais fornecedores nunca são reembolsáveis.
        """
        company = company or self.env.company
        limite = fields.Date.subtract(
            fields.Date.context_today(self), months=meses)

        faturas = self.env["account.move"].sudo().search([
            ("move_type", "in", ("in_invoice", "in_refund")),
            ("state", "=", "posted"),
            ("company_id", "=", company.id),
            ("invoice_date", ">=", limite),
            ("partner_id", "!=", False),
        ])

        lidas = 0
        for fatura in faturas:
            for linha in fatura.invoice_line_ids:
                # Ver comentário em account_move_nfe._post.
                if linha.display_type != 'product':
                    continue
                lidas += 1
                self.gz_registrar(
                    fatura.partner_id,
                    linha.analytic_distribution or {},
                    descricao=linha.name,
                    company=company, origem="historico",
                )

        _logger.info(
            "GZ analítica: %s linha(s) de %s fatura(s) em %s meses "
            "(empresa %s).", lidas, len(faturas), meses, company.name)
        return {
            "faturas_analisadas": len(faturas),
            "linhas_lidas": lidas,
            "padroes": self.sudo().search_count([
                ("company_id", "=", company.id)]),
        }

    def action_aprender_do_historico(self):
        resultado = self.gz_aprender_do_historico()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Aprendizado concluído"),
                "message": _(
                    "%(linhas)s linha(s) de %(faturas)s fatura(s). A memória "
                    "tem agora %(padroes)s padrão(ões)."
                ) % {
                    "linhas": resultado["linhas_lidas"],
                    "faturas": resultado["faturas_analisadas"],
                    "padroes": resultado["padroes"],
                },
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
