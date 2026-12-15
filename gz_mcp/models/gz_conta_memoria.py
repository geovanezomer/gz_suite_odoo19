# -*- coding: utf-8 -*-
"""Memória de conta contábil: aprender onde cada despesa costuma cair.

O problema
----------
Um plano de contas brasileiro completo tem centenas de contas — na base
desta consultoria, 753. Quando chega a fatura da concessionária de
energia, o operador precisa decidir entre "Energia Elétrica",
"Utilidades e Serviços" e "Despesas Gerais Administrativas". Ele decide,
e no mês seguinte pode decidir diferente.

O prejuízo maior não é o tempo gasto: é que a **mesma despesa cai em
contas diferentes ao longo do ano**. O comparativo mensal do DRE deixa de
significar alguma coisa, e ninguém percebe — não há erro, não há aviso,
os totais fecham. É o mesmo tipo de falha silenciosa que a revisão
inteira tratou de eliminar.

A resposta já está na base
--------------------------
As faturas dos últimos doze meses contêm a classificação que o contador
aceitou. Ela só está dispersa em centenas de lançamentos. Este modelo a
consolida: **parceiro (+ descrição do item) → conta**, com contagem de
ocorrências.

Duas granularidades
-------------------
Um mesmo fornecedor pode ter naturezas diferentes. Um posto de
combustível vende gasolina (custo de frota) e também o lanche do
frentista (despesa administrativa). Por isso a memória guarda dois
níveis:

* **parceiro + descrição** — mais específico, consultado primeiro;
* **parceiro** — a conta predominante daquele fornecedor, usada quando a
  descrição não casa com nada conhecido.

A descrição passa pela mesma normalização da memória de conciliação:
sem datas, sem números de documento, sem acento. "GASOLINA COMUM 45,3L" e
"GASOLINA COMUM 38,7L" viram o mesmo padrão.

O que este modelo NÃO faz
-------------------------
**Não classifica por CNAE nem por palavra-chave.** Parece mais
inteligente e é pior: inventa uma taxonomia que ninguém validou, enquanto
o histórico da própria operação já contém a resposta que o contador
aceitou. Aqui só se aprende do que foi efetivamente lançado.

**Não escolhe sozinha.** Preenche o campo e diz por quê. A fatura fica em
rascunho e alguém confirma — inclusive porque a correção também ensina.

A irmã desta memória
--------------------
Existe um segundo modelo de "regra aprendida" no módulo:
``gz.conciliacao.memoria`` (``gz_conciliacao_memoria.py``). Não é
redundância — a CHAVE é outra, e é isso que separa os dois:

- **aqui**: parceiro → conta. A pergunta é "onde a fatura DESTE
  fornecedor costuma cair?". O parceiro é conhecido; o texto não
  importa.
- **lá**: assinatura do histórico do extrato → contrapartida. A
  pergunta é "o que É esta linha de extrato?". O parceiro em geral
  NÃO é conhecido — só o texto do banco.

Unificar num modelo só exigiria uma chave polimórfica (ora partner_id,
ora texto normalizado) e as consultas de um lado pagariam o custo do
outro. Dois modelos pequenos e óbvios > um genérico e obscuro.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)

# Abaixo disto a memória existe mas não sugere. Uma única classificação
# pode ter sido descuido de quem lançou.
MINIMO_OCORRENCIAS = 3

# Um fornecedor cuja conta predominante representa menos que isto do
# histórico não tem conta predominante — tem naturezas misturadas, e
# sugerir a mais frequente seria chute com aparência de dado.
PREDOMINANCIA_MINIMA = 0.6


class GzContaMemoria(models.Model):
    _name = "gz.conta.memoria"
    _description = "Memória de classificação contábil"
    _order = "ocorrencias desc, ultima_vez desc"
    _rec_name = "display_name"

    partner_id = fields.Many2one(
        "res.partner", string="Fornecedor", required=True, index=True,
        ondelete="cascade")
    padrao_item = fields.Char(
        string="Padrão do item", index=True, readonly=True,
        help="Parte estável da descrição do item, sem números e datas. "
             "Em branco, a memória vale para o fornecedor inteiro.")
    # ------------------------------------------------------------------
    # NCM: o terceiro nível, e o mais específico dos três
    #
    # A memória aprendia por FORNECEDOR e por PADRÃO DO ITEM — a parte
    # estável da descrição, sem números e datas. Isso falha quando o
    # emissor muda o texto: "BROCA ZEKRYA 28 LONGA" e "BROCA ZEKRYA
    # 28L" viram padrões diferentes e a memória não reconhece.
    #
    # O NCM não muda. É o mesmo código em qualquer descrição, de
    # qualquer emissor. Guardá-lo aqui faz a memória aprender por algo
    # que o fornecedor não pode reescrever.
    #
    # NÃO é a tabela de regras — essa é a `gz.codigo.servico.conta`,
    # que você declara. Aqui é OBSERVAÇÃO: "as notas deste fornecedor
    # com este NCM foram classificadas assim". Quando as duas
    # discordam, é sinal de exceção real, e a divergência aparece na
    # sugestão em vez de uma calar a outra.
    # ------------------------------------------------------------------
    ncm = fields.Char(
        string="NCM", index=True, readonly=True,
        help="Código da mercadoria, quando a linha veio de uma NF-e. "
             "Mais estável que a descrição: o mesmo item pode aparecer "
             "escrito de três jeitos e o NCM continua igual.")
    codigo_servico = fields.Char(
        string="Cód. serviço", index=True, readonly=True,
        help="Código de tributação do ISS, quando a linha veio de uma "
             "NFS-e.")

    exemplo = fields.Char(
        string="Exemplo real", readonly=True,
        help="Uma descrição que gerou este padrão, para conferir se o "
             "agrupamento faz sentido.")
    account_id = fields.Many2one(
        "account.account", string="Conta", required=True, ondelete="cascade")
    move_type = fields.Selection([
        ("in_invoice", "Fatura de fornecedor"),
        ("out_invoice", "Fatura de cliente"),
    ], string="Tipo", default="in_invoice", required=True, index=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, index=True,
        default=lambda s: s.env.company, ondelete="cascade")
    ocorrencias = fields.Integer(string="Vezes", default=1, readonly=True)
    valor_medio = fields.Monetary(
        string="Valor médio", currency_field="currency_id", readonly=True)
    currency_id = fields.Many2one(
        "res.currency", related="company_id.currency_id", readonly=True)
    ultima_vez = fields.Date(string="Última vez", readonly=True)
    ativo = fields.Boolean(
        string="Ativa", default=True,
        help="Desmarque para que esta classificação deixe de ser sugerida, "
             "sem apagar o histórico de aprendizado.")
    confiavel = fields.Boolean(
        string="Confiável", compute="_compute_confiavel", store=True)
    display_name = fields.Char(compute="_compute_display_name", store=False)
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

    @api.depends("partner_id", "padrao_item", "account_id")
    def _compute_display_name(self):
        for rec in self:
            alvo = rec.padrao_item or _("(todo o fornecedor)")
            rec.display_name = "%s — %s → %s" % (
                rec.partner_id.display_name or "?", alvo,
                rec.account_id.code or rec.account_id.name or "?")

    # B17 (09/10/2026): o NCM e o código de serviço fazem parte da chave.
    # Sem eles, o registro do nível do NCM (padrão vazio + NCM) colidia
    # com o do nível geral (padrão vazio, sem NCM) do mesmo fornecedor e
    # conta — e o cadastro por NCM era recusado como "já existe".
    @api.constrains("partner_id", "padrao_item", "account_id",
                    "company_id", "move_type", "ncm", "codigo_servico")
    def _check_unica(self):
        for rec in self:
            if self.search_count([
                ("id", "!=", rec.id),
                ("partner_id", "=", rec.partner_id.id),
                ("padrao_item", "=", rec.padrao_item or False),
                ("account_id", "=", rec.account_id.id),
                ("company_id", "=", rec.company_id.id),
                ("move_type", "=", rec.move_type),
                ("ncm", "=", rec.ncm or False),
                ("codigo_servico", "=", rec.codigo_servico or False),
            ]):
                raise ValidationError(_(
                    "Já existe memória para %(parceiro)s / %(item)s nesta "
                    "conta."
                ) % {"parceiro": rec.partner_id.display_name,
                     "item": rec.padrao_item or _("todo o fornecedor")})

    # ------------------------------------------------------------------
    # Normalização do item
    # ------------------------------------------------------------------
    @api.model
    def _gz_padrao_item(self, descricao):
        """Parte estável da descrição do item.

        Reaproveita ``gz.conciliacao.memoria._gz_assinatura``: o problema
        é o mesmo — separar o que se repete do que varia a cada
        documento — e duas normalizações divergiriam com o tempo, que foi
        o defeito que esta revisão encontrou quatro vezes em módulos
        diferentes.
        """
        return self.env["gz.conciliacao.memoria"]._gz_assinatura(descricao)

    # ------------------------------------------------------------------
    # Registro
    # ------------------------------------------------------------------
    @api.model
    def gz_registrar(self, partner, account, descricao=None, valor=0.0,
                     move_type="in_invoice", company=None, origem="uso",
                     ncm=None, codigo_servico=None):
        """Registra ou reforça uma classificação.

        Grava em até **três níveis**, do mais específico ao mais geral:

          1. parceiro + NCM      — quando a nota traz o código
          2. parceiro + item     — o padrão estável da descrição
          3. parceiro            — responde quando o item é novo

        O nível do NCM foi acrescentado porque o texto da descrição
        muda e o código não. "BROCA ZEKRYA 28 LONGA" e "BROCA ZEKRYA
        28L" são o mesmo item para quem compra, e padrões diferentes
        para quem lê texto.
        """
        if not partner or not account:
            return self.browse()
        company = company or self.env.company
        hoje = fields.Date.context_today(self)
        padrao = self._gz_padrao_item(descricao)

        codigo = self._gz_digitos(ncm) or (codigo_servico or "").strip()
        campo_codigo = "ncm" if self._gz_digitos(ncm) else "codigo_servico"

        registros = self.browse()
        for alvo in ({padrao, False} if padrao else {False}):
            registros |= self._gz_reforcar(
                partner, account, alvo, descricao, valor, move_type,
                company, hoje, origem)

        # Nível do código: separado dos outros dois, e não uma variação
        # deles. Uma linha com NCM e padrão_item vazio responde por
        # QUALQUER item daquele fornecedor com aquele código — que é
        # justamente o que queremos quando a descrição muda.
        if codigo:
            registros |= self._gz_reforcar(
                partner, account, False, descricao, valor, move_type,
                company, hoje, origem, codigo=codigo,
                campo_codigo=campo_codigo)
        return registros

    @staticmethod
    def _gz_digitos(valor):
        return "".join(c for c in (valor or "") if c.isdigit())

    @api.model
    def _gz_reforcar(self, partner, account, padrao, descricao, valor,
                     move_type, company, hoje, origem, codigo=None,
                     campo_codigo="ncm"):
        dominio = [
            ("partner_id", "=", partner.id),
            ("padrao_item", "=", padrao or False),
            ("account_id", "=", account.id),
            ("company_id", "=", company.id),
            ("move_type", "=", move_type),
            # B17: os DOIS códigos na busca. Só o do campo usado deixava o
            # nível geral (sem código) reforçar o registro de código de
            # serviço do mesmo fornecedor — que também tem NCM vazio.
            ("ncm", "=", (codigo or False) if campo_codigo == "ncm" else False),
            ("codigo_servico", "=", (codigo or False)
             if campo_codigo == "codigo_servico" else False),
        ]
        existente = self.sudo().search(dominio, limit=1)
        if existente:
            n = existente.ocorrencias
            existente.sudo().write({
                "ocorrencias": n + 1,
                "ultima_vez": hoje,
                "valor_medio": (existente.valor_medio * n + abs(valor)) / (n + 1),
            })
            return existente
        return self.sudo().create({
            "partner_id": partner.id,
            "padrao_item": padrao or False,
            "exemplo": (descricao or "")[:120],
            "account_id": account.id,
            "company_id": company.id,
            "move_type": move_type,
            "ocorrencias": 1,
            "valor_medio": abs(valor),
            "ultima_vez": hoje,
            "origem": origem,
            campo_codigo: codigo or False,
        })

    # ------------------------------------------------------------------
    # Consulta
    # ------------------------------------------------------------------
    @api.model
    def gz_sugerir(self, partner, descricao=None, move_type="in_invoice",
                   company=None, ncm=None, codigo_servico=None):
        """Conta sugerida para este fornecedor e item.

        :returns: ``{}`` ou um dicionário com ``account_id``, ``conta``,
            ``ocorrencias``, ``nivel`` e ``razao``.

        Ordem: primeiro o específico (parceiro + item), depois o geral
        (parceiro). O geral só responde quando é **predominante** — um
        fornecedor cujas notas se espalham por cinco contas não tem conta
        habitual, e responder a mais frequente seria chute com aparência
        de dado.
        """
        if not partner:
            return {}
        company = company or self.env.company

        # O código vem ANTES do padrão do item.
        #
        # Ele é mais estável: o emissor reescreve a descrição, mas não
        # o NCM. Uma memória por código responde mesmo quando o texto
        # do item nunca apareceu igual antes.
        codigo = self._gz_digitos(ncm) or (codigo_servico or "").strip()
        if codigo:
            campo = "ncm" if self._gz_digitos(ncm) else "codigo_servico"
            achado = self.sudo().search([
                ("partner_id", "=", partner.id),
                ("company_id", "=", company.id),
                ("move_type", "=", move_type),
                (campo, "=", codigo),
                ("ativo", "=", True),
            ], order="ocorrencias desc", limit=1)
            if achado:
                return {
                    "account_id": achado.account_id.id,
                    "conta": achado.account_id.display_name,
                    "ocorrencias": achado.ocorrencias,
                    "nivel": "codigo",
                    "razao": _(
                        "Este fornecedor com %(rotulo)s %(cod)s foi "
                        "classificado assim %(n)s vez(es)."
                    ) % {"rotulo": "NCM" if campo == "ncm" else "cód.",
                         "cod": codigo, "n": achado.ocorrencias},
                }

        base = [
            ("partner_id", "=", partner.id),
            ("company_id", "=", company.id),
            ("move_type", "=", move_type),
            ("confiavel", "=", True),
        ]

        padrao = self._gz_padrao_item(descricao)
        if padrao:
            especifico = self.sudo().search(
                base + [("padrao_item", "=", padrao)],
                order="ocorrencias desc", limit=1)
            if especifico:
                return self._gz_resposta(especifico, "item", _(
                    'Itens com a descrição "%(padrao)s" deste fornecedor '
                    'foram classificados %(n)s vez(es) em %(conta)s.'
                ) % {"padrao": padrao, "n": especifico.ocorrencias,
                     "conta": especifico.account_id.display_name})

        # B17: o nível GERAL é o fornecedor inteiro — sem os registros do
        # nível do NCM/serviço, que também têm padrão vazio e inflavam a
        # contagem (uma nota com NCM contava duas vezes).
        gerais = self.sudo().search(
            base + [("padrao_item", "=", False), ("ncm", "=", False),
                    ("codigo_servico", "=", False)],
            order="ocorrencias desc")
        if not gerais:
            return {}

        total = sum(gerais.mapped("ocorrencias"))
        principal = gerais[0]
        if total and (principal.ocorrencias / total) < PREDOMINANCIA_MINIMA:
            return {
                "indefinido": True,
                "razao": _(
                    "Este fornecedor tem notas em %(n)s contas diferentes, "
                    "sem uma predominante. Escolha conforme o item — e a "
                    "escolha passa a ser aprendida."
                ) % {"n": len(gerais)},
                "candidatas": [{
                    "account_id": g.account_id.id,
                    "conta": g.account_id.display_name,
                    "ocorrencias": g.ocorrencias,
                } for g in gerais[:5]],
            }

        return self._gz_resposta(principal, "fornecedor", _(
            "%(n)s de %(total)s nota(s) deste fornecedor foram "
            "classificadas em %(conta)s."
        ) % {"n": principal.ocorrencias, "total": total,
             "conta": principal.account_id.display_name})

    @api.model
    def _gz_resposta(self, registro, nivel, razao):
        return {
            "id": registro.id,
            "account_id": registro.account_id.id,
            "conta": "%s %s" % (registro.account_id.code or "",
                                registro.account_id.name or ""),
            "ocorrencias": registro.ocorrencias,
            "valor_medio": registro.valor_medio,
            "nivel": nivel,
            "razao": razao,
            "observacao": _(
                "Sugestão baseada no histórico de lançamentos, não em "
                "regra cadastrada. Confirme antes de lançar — a correção "
                "também é aprendida."),
        }

    # ------------------------------------------------------------------
    # Aprendizado retroativo
    # ------------------------------------------------------------------
    @api.model
    @api.model
    def gz_cron_reforcar(self, meses=3):
        """Reforça a memória com o que foi lançado FORA do fluxo normal.

        **O buraco que isto fecha.** A memória aprende no `_post` da
        fatura — o caminho principal. Mas nem tudo passa por lá:

        * fatura importada por planilha ou API;
        * conta CORRIGIDA depois de postada (o `_post` já rodou com a
          errada, e a correção nunca é aprendida);
        * lançamento feito antes de o módulo existir;
        * fatura vinda de outro fluxo que não chama `_post` do Odoo.

        Sem reforço, a memória guarda a primeira decisão e ignora a
        correção — que é justamente a decisão MAIS confiável, porque
        alguém olhou e mudou.

        Roda para TODAS as empresas: a memória é por empresa, e um cron
        que só olha `env.company` deixaria quatro para trás em silêncio
        — o mesmo defeito que a sincronização de notas tinha.

        Três meses de janela é suficiente: o que for mais antigo já foi
        aprendido em execuções anteriores, e reler doze meses toda
        semana seria trabalho repetido.
        """
        total = {"faturas": 0, "aprendidas": 0, "empresas": 0}
        for empresa in self.env["res.company"].sudo().search([]):
            for tipo in ("in_invoice", "out_invoice"):
                try:
                    r = self.gz_aprender_do_historico(
                        meses=meses, company=empresa, move_type=tipo)
                    total["faturas"] += r.get("faturas_analisadas", 0)
                    total["aprendidas"] += r.get("aprendidas", 0)
                except Exception as erro:
                    # Uma empresa com problema não pode impedir as
                    # outras de aprender.
                    _logger.warning(
                        "Reforço da memória falhou em %s (%s): %s",
                        empresa.name, tipo, erro)
            total["empresas"] += 1

        # A memória de CONCILIAÇÃO (`gz.conciliacao.memoria`) NÃO é mais
        # reforçada aqui (T18, 11/10/2026 — defeito D-3).
        #
        # O reforço semanal relia 3 meses de linhas conciliadas e
        # incrementava `ocorrencias` sem chave de idempotência: a mesma
        # linha contava ~13 vezes na janela, e decisões únicas passavam do
        # limiar "confiável a partir de 3" só por repetição. O aprendizado
        # de conciliação passou para o `gz_conciliacao` (padrão + evento,
        # índice único por linha, reconstrução idempotente). O modelo
        # antigo continua no banco, inerte, até a limpeza V-B.
        #
        # A parte de `gz.conta.memoria` (faturas) acima continua.

        _logger.info(
            "Reforço da memória: %(a)s classificação(ões) de %(f)s "
            "fatura(s) em %(e)s empresa(s).", {
                "a": total["aprendidas"], "f": total["faturas"],
                "e": total["empresas"]})
        return total

    def gz_aprender_do_historico(self, meses=12, company=None,
                                 move_type="in_invoice"):
        """Monta a memória a partir das faturas já lançadas.

        Memória que só aprende em uso leva meses para servir. As faturas
        do último ano já contêm a classificação que o contador aceitou —
        ela só está dispersa.

        Considera apenas faturas **postadas**: rascunho é intenção, não
        decisão, e aprender de rascunho ensinaria o erro que ainda ia ser
        corrigido.
        """
        company = company or self.env.company
        limite = fields.Date.subtract(
            fields.Date.context_today(self), months=meses)

        faturas = self.env["account.move"].sudo().search([
            ("move_type", "=", move_type),
            ("state", "=", "posted"),
            ("company_id", "=", company.id),
            ("invoice_date", ">=", limite),
            ("partner_id", "!=", False),
        ])

        aprendidas, linhas_lidas = 0, 0
        for fatura in faturas:
            for linha in fatura.invoice_line_ids:
                # Ver comentário em account_move_nfe._post: display_type
                # da linha de produto é 'product', não False.
                if linha.display_type != 'product' or not linha.account_id:
                    continue
                linhas_lidas += 1
                self.gz_registrar(
                    fatura.partner_id, linha.account_id,
                    descricao=linha.name,
                    valor=abs(linha.price_subtotal),
                    move_type=move_type, company=company,
                    origem="historico",
                )
                aprendidas += 1

        _logger.info(
            "GZ conta memória: %s linha(s) aprendida(s) de %s fatura(s) "
            "em %s meses (empresa %s).",
            aprendidas, len(faturas), meses, company.name)
        return {
            "faturas_analisadas": len(faturas),
            "linhas_lidas": linhas_lidas,
            "aprendidas": aprendidas,
            "padroes": self.sudo().search_count([
                ("company_id", "=", company.id),
                ("move_type", "=", move_type),
            ]),
        }

    def action_aprender_do_historico(self):
        resultado = self.gz_aprender_do_historico()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Aprendizado concluído"),
                "message": _(
                    "%(linhas)s linha(s) de %(faturas)s fatura(s) "
                    "analisadas. A memória tem agora %(padroes)s padrão(ões)."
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


class AiToolConta(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("conta_sugerir")
    def _gz_conta_sugerir(self, params):
        """Que conta usar para este fornecedor, segundo o histórico.

        Responde a pergunta que o operador faz o dia inteiro diante de um
        plano de centenas de contas: "a fatura da concessionária de
        energia vai em qual conta?".

        Não decide: devolve a conta habitual, quantas vezes foi usada, e
        as alternativas quando o fornecedor não tem predominância.
        """
        Memoria = self._gz_env("gz.conta.memoria", "read")
        Partner = self._gz_env("res.partner", "read")

        partner = False
        if params.get("partner_id"):
            partner = Partner.browse(params["partner_id"]).exists()
        elif params.get("documento"):
            documento = "".join(
                c for c in str(params["documento"]) if c.isdigit())
            self.env.cr.execute(
                """
                SELECT id FROM res_partner
                 WHERE vat IS NOT NULL
                   AND regexp_replace(vat, '\\D', '', 'g') = %s
                 LIMIT 1
                """, (documento,))
            achado = self.env.cr.fetchone()
            partner = Partner.browse(achado[0]) if achado else False
        elif params.get("nome"):
            partner = Partner.search(
                [("name", "ilike", params["nome"])], limit=1)

        if not partner:
            return {
                "sucesso": False,
                "motivo": _(
                    "Informe partner_id, documento (CNPJ/CPF) ou nome do "
                    "fornecedor."),
            }

        sugestao = Memoria.gz_sugerir(
            partner,
            descricao=params.get("descricao"),
            move_type=params.get("move_type") or "in_invoice",
            company=self._gz_company(),
        )
        if not sugestao:
            return {
                "sucesso": True,
                "fornecedor": partner.display_name,
                "sugestao": {},
                "motivo": _(
                    "Sem histórico suficiente para este fornecedor. São "
                    "necessários pelo menos %s lançamentos anteriores para "
                    "que a memória sugira algo."
                ) % MINIMO_OCORRENCIAS,
            }

        return {
            "sucesso": True,
            "fornecedor": partner.display_name,
            "sugestao": sugestao,
        }
