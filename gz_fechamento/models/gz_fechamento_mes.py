# -*- coding: utf-8 -*-
"""Fechamento de competência.

A pergunta que este modelo responde
-----------------------------------
Todo dia 1º alguém pergunta: *"posso fechar julho?"*. A resposta hoje
depende de abrir cinco telas e lembrar de todas elas. Os ingredientes já
existem espalhados pelo sistema — notas sem manifestação com prazo
correndo, NF-e na caixa a lançar, extrato não conciliado, faturas em
rascunho, títulos vencidos sem cobrança. Falta o lugar que junta.

Verificações plugáveis, e por quê
---------------------------------
As verificações vivem em ``_gz_verificacoes()``, que cada módulo estende
acrescentando as suas. Este arquivo conhece apenas o que ``account``
oferece.

A alternativa óbvia — este modelo consultando ``gz.nfe.recebida``
diretamente — recriaria a dependência que a Fase 1 desfez: uma camada de
apresentação de 341 linhas arrastando a stack de IA inteira. O módulo que
é dono de cada modelo é que sabe verificá-lo.

Consequência prática: a lista de verificações muda conforme o que está
instalado, e isso está certo. Base sem a caixa de entrada de NF-e não tem
por que ser cobrada por notas não lançadas.

Bloqueante e informativo
------------------------
Nem toda pendência impede fechar. Manifestação com prazo vencido é
irreversível — perdeu, perdeu. Fatura em rascunho é apenas trabalho não
terminado, e às vezes é rascunho de propósito.

Marcar tudo como bloqueante treina o operador a ignorar o bloqueio, que é
como um controle deixa de controlar. Só é bloqueante o que produz dano
que não se desfaz.
"""
import calendar
import logging
from datetime import date, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import RedirectWarning, UserError

_logger = logging.getLogger(__name__)

# Nomes fixos, não ``calendar.month_name``.
#
# ``calendar.month_name`` usa o locale do processo Python, que no container
# é C/en_US — e por isso a competência aparecia como "July/2026". Definir
# locale no processo do Odoo é má ideia: afeta formatação de número e data
# de tudo, inclusive de outros módulos.
#
# Passar pelo ``_()`` de tradução também não resolveria: o rótulo do
# Selection é avaliado na definição do campo, antes de haver idioma de
# usuário no contexto.
MESES = [
    ('1', 'Janeiro'), ('2', 'Fevereiro'), ('3', 'Março'),
    ('4', 'Abril'), ('5', 'Maio'), ('6', 'Junho'),
    ('7', 'Julho'), ('8', 'Agosto'), ('9', 'Setembro'),
    ('10', 'Outubro'), ('11', 'Novembro'), ('12', 'Dezembro'),
]


class GzFechamentoMes(models.Model):
    _name = "gz.fechamento.mes"
    _description = "Fechamento de competência"
    _order = "ano desc, mes desc"
    _rec_name = "display_name"
    # gz.extensivel: dá o _gz_contribuir, que isola a contribuição de
    # cada módulo no checklist. Sem ele, um implementador quebrado
    # derruba a cadeia inteira de _gz_verificacoes.
    _inherit = ["mail.thread", "mail.activity.mixin", "gz.extensivel"]

    ano = fields.Integer(
        string="Ano", required=True,
        default=lambda s: fields.Date.context_today(s).year, tracking=True)
    competencia = fields.Char(
        string="Competência", compute="_compute_competencia", store=True,
        help="Mês e ano em texto, para exibição e ordenação. O campo 'ano' é "
             "Integer e o Odoo o formata como quantidade — aparecia '2.026' "
             "na tela. Não há widget nativo que suprima o separador de "
             "milhar, e mudar o locale do processo afetaria a formatação de "
             "todos os módulos.")
    mes = fields.Selection(
        MESES,
        string="Mês", required=True, tracking=True,
        default=lambda s: str(fields.Date.context_today(s).month))
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda s: s.env.company, tracking=True)
    display_name = fields.Char(compute="_compute_display_name", store=False)

    state = fields.Selection([
        ("aberto", "Aberto"),
        ("conferido", "Conferido"),
        ("fechado", "Fechado"),
    ], string="Situação", default="aberto", required=True, tracking=True)

    data_conferencia = fields.Datetime(string="Conferido em", readonly=True)
    conferido_por = fields.Many2one(
        "res.users", string="Conferido por", readonly=True)
    data_fechamento = fields.Datetime(string="Fechado em", readonly=True)
    fechado_por = fields.Many2one(
        "res.users", string="Fechado por", readonly=True)
    observacao = fields.Text(string="Observações do fechamento")

    # "Verificações", não "Situação": o campo state já usa esse rótulo, e
    # dois campos com o mesmo label no mesmo modelo confundem na
    # exportação e no seletor de campos. Além disso este campo é o
    # checklist, não a situação do fechamento.
    resumo_html = fields.Html(
        string="Verificações", compute="_compute_resumo", sanitize=False)
    pendencias_bloqueantes = fields.Integer(
        compute="_compute_resumo", string="Bloqueantes")
    pendencias_totais = fields.Integer(
        compute="_compute_resumo", string="Pendências")


    @api.depends("ano", "mes")
    def _compute_competencia(self):
        nomes = dict(MESES)
        for rec in self:
            rec.competencia = "%s/%s" % (
                nomes.get(rec.mes, rec.mes or ""), rec.ano or "")

    @api.depends("ano", "mes", "company_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s — %s" % (
                rec.competencia or "", rec.company_id.name or "")

    @api.constrains("ano", "mes", "company_id")
    def _check_unico(self):
        for rec in self:
            if self.search_count([
                ("id", "!=", rec.id), ("ano", "=", rec.ano),
                ("mes", "=", rec.mes),
                ("company_id", "=", rec.company_id.id),
            ]):
                raise UserError(_(
                    "Já existe fechamento para %s.") % rec.display_name)

    # ------------------------------------------------------------------
    # Período
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Ligação com o arquivo mensal
    # ------------------------------------------------------------------
    arquivo_mensal_id = fields.Many2one(
        "gz.arquivo.mensal", string="Arquivo do mês",
        compute="_compute_arquivo_mensal_id",
        help="O pacote de documentos desta competência.")

    # UMA busca para o conjunto, e distribuição em memória.
    #
    # A versão anterior fazia `search` DENTRO do laço: uma consulta por
    # registro. Compute roda a cada leitura — em listagem, a cada
    # paginação —, então trinta linhas na tela eram trinta consultas, e
    # o custo cresce com o histórico sem aparecer em lugar nenhum.
    #
    # A chave é (empresa, ano, mês), que é a mesma combinação que a
    # constraint de unicidade garante ser única.
    @api.depends("company_id", "ano", "mes")
    def _compute_arquivo_mensal_id(self):
        Arquivo = self.env["gz.arquivo.mensal"]
        candidatos = Arquivo.search([
            ("company_id", "in", self.company_id.ids),
            ("ano", "in", self.mapped("ano")),
            ("mes", "in", self.mapped("mes")),
        ])
        por_chave = {}
        for arquivo in candidatos:
            por_chave.setdefault(
                (arquivo.company_id.id, arquivo.ano, arquivo.mes), arquivo)
        for rec in self:
            rec.arquivo_mensal_id = por_chave.get(
                (rec.company_id.id, rec.ano, rec.mes), Arquivo)

    def action_gz_arquivo_mensal(self):
        """Abre o arquivo da competência, criando se ainda não existe.

        Criar na hora, em vez de exigir que alguém preencha empresa e
        competência de novo, é o que faz a ligação valer: o fechamento
        já sabe de qual mês está falando.
        """
        self.ensure_one()
        arquivo = self.arquivo_mensal_id
        if not arquivo:
            arquivo = self.env["gz.arquivo.mensal"].create({
                "company_id": self.company_id.id,
                "ano": self.ano,
                "mes": self.mes,
            })
        return {
            "type": "ir.actions.act_window",
            "name": _("Arquivo do Mês"),
            "res_model": "gz.arquivo.mensal",
            "res_id": arquivo.id,
            "view_mode": "form",
            "target": "current",
        }

    def _gz_periodo(self):
        """Primeiro e último dia da competência."""
        self.ensure_one()
        mes = int(self.mes)
        primeiro = date(self.ano, mes, 1)
        ultimo = date(self.ano, mes, calendar.monthrange(self.ano, mes)[1])
        return primeiro, ultimo

    # ------------------------------------------------------------------
    # Verificações — ponto de extensão
    # ------------------------------------------------------------------
    def _gz_verificacoes(self):
        """Lista de verificações da competência.

        Cada item é um dicionário::

            {
                'codigo': 'faturas_rascunho',
                'titulo': 'Faturas em rascunho',
                'quantidade': 3,
                'bloqueante': False,
                'detalhe': 'texto explicando o que fazer',
                'action': {...}   # opcional, abre a tela que resolve
            }

        Módulos que possuem modelos próprios acrescentam suas verificações
        sobrescrevendo este método e chamando ``super()``.
        """
        self.ensure_one()
        inicio, fim = self._gz_periodo()
        Move = self.env["account.move"]
        base = [("company_id", "=", self.company_id.id)]

        verificacoes = []

        # ---- 1. Faturas em rascunho na competência --------------------
        rascunhos = Move.search(base + [
            ("state", "=", "draft"),
            ("move_type", "in", ("in_invoice", "in_refund",
                                 "out_invoice", "out_refund")),
            ("invoice_date", ">=", inicio),
            ("invoice_date", "<=", fim),
        ])
        verificacoes.append({
            "codigo": "faturas_rascunho",
            "titulo": _("Faturas em rascunho"),
            "quantidade": len(rascunhos),
            "bloqueante": False,
            "detalhe": _(
                "Faturas com data nesta competência que ainda não foram "
                "lançadas. Nem toda precisa ser lançada — algumas são "
                "rascunho de propósito —, mas vale conferir."),
            "action": self._gz_action("account.move", rascunhos.ids,
                                      _("Faturas em rascunho")),
        })

        # ---- 2. Extrato não conciliado --------------------------------
        StLine = self.env["account.bank.statement.line"]
        nao_conciliadas = StLine.search(base + [
            ("is_reconciled", "=", False),
            ("date", ">=", inicio), ("date", "<=", fim),
        ])
        verificacoes.append({
            "codigo": "extrato_pendente",
            "titulo": _("Linhas de extrato não conciliadas"),
            "quantidade": len(nao_conciliadas),
            "bloqueante": True,
            "detalhe": _(
                "Movimento bancário sem contrapartida definida. Fechar com "
                "extrato em aberto significa fechar com o saldo contábil "
                "divergente do bancário — e o acerto depois exige reabrir "
                "o período."),
            "action": self._gz_action(
                "account.bank.statement.line", nao_conciliadas.ids,
                _("Extrato a conciliar")),
        })

        # ---- 2b. Extrato não conciliado de meses anteriores -----------
        # FIN-4 (11/11/2026): fechar grava a trava global
        # (`fiscalyear_lock_date`), e o Odoo a RECUSA com linha de extrato
        # não conciliada até a data — de qualquer mês, não só deste
        # (`res.company._validate_locks`). O critério é o do próprio Odoo
        # (`_get_unreconciled_statement_lines_domain`), para o checklist
        # dizer antes, em português, o que o Odoo recusaria depois.
        anteriores = StLine.search(
            self.company_id._get_unreconciled_statement_lines_domain(
                inicio - timedelta(days=1)))
        verificacoes.append({
            "codigo": "extrato_pendente_anterior",
            "titulo": _("Extrato de meses anteriores não conciliado"),
            "quantidade": len(anteriores),
            "bloqueante": True,
            "detalhe": _(
                "Linhas de extrato de antes desta competência ainda sem "
                "conciliação. Fechar trava a contabilidade até o fim do mês, "
                "e o Odoo não trava com extrato em aberto no período: concilie "
                "(ou apague a linha duplicada) antes de fechar."),
            "action": self._gz_action(
                "account.bank.statement.line", anteriores.ids,
                _("Extrato anterior a conciliar")),
        })

        # ---- 3. Lançamentos não postados ------------------------------
        lancamentos = Move.search(base + [
            ("state", "=", "draft"),
            ("move_type", "=", "entry"),
            ("date", ">=", inicio), ("date", "<=", fim),
        ])
        verificacoes.append({
            "codigo": "lancamentos_rascunho",
            "titulo": _("Lançamentos contábeis em rascunho"),
            "quantidade": len(lancamentos),
            "bloqueante": True,
            "detalhe": _(
                "Lançamento em rascunho não entra em nenhum relatório. "
                "Fechar assim produz demonstrativo incompleto sem que nada "
                "acuse o problema."),
            "action": self._gz_action("account.move", lancamentos.ids,
                                      _("Lançamentos a postar")),
        })

        # ---- 4. Títulos vencidos sem cobrança -------------------------
        vencidos = Move.search(base + [
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "<", fim),
        ])
        verificacoes.append({
            "codigo": "titulos_vencidos",
            "titulo": _("Títulos a receber vencidos"),
            "quantidade": len(vencidos),
            "bloqueante": False,
            "detalhe": _(
                "Não impede o fechamento, mas é a hora de olhar: título "
                "vencido que atravessa competências sem cobrança nem "
                "provisão distorce o resultado."),
            "action": self._gz_action("account.move", vencidos.ids,
                                      _("Títulos vencidos")),
        })

        # ---- 5. Notas recebidas não lançadas --------------------------
        #
        # **O buraco que isto fecha.** As quatro verificações acima olham
        # o que ESTÁ na contabilidade. Nenhuma olhava o que DEVERIA
        # estar: a nota que a Receita registrou contra o CNPJ, chegou na
        # caixa de entrada e ficou lá.
        #
        # O mês fecha, o crédito de PIS/COFINS não é aproveitado, e a
        # despesa não entra no resultado — que passa a mostrar lucro que
        # não existe. Ninguém percebe porque nada acusa: a nota está
        # visível numa tela que ninguém abre no fechamento.
        #
        # É BLOQUEANTE, ao contrário de "faturas em rascunho": rascunho
        # pode ser deliberado; nota de fornecedor não lançada, não. Ou
        # entra, ou é marcada como ignorada com motivo.
        #
        # A verificação é tolerante à ausência do módulo — o
        # `gz_fechamento` não depende do `gz_mcp`.
        Recebida = self.env.get("gz.nfe.recebida")
        if Recebida is not None:
            nao_lancadas = Recebida.search([
                ("company_id", "=", self.company_id.id),
                ("data_emissao", ">=", inicio),
                ("data_emissao", "<=", fim),
                ("move_id", "=", False),
                ("estado_lancamento", "!=", "ignorada"),
                # Cancelada ou denegada não deve ser lançada — cobrá-la
                # aqui geraria ruído que ensina a ignorar o alerta.
                ("aproveitavel", "=", True),
            ])
            valor = sum(nao_lancadas.mapped("valor_total"))
            verificacoes.append({
                "codigo": "notas_nao_lancadas",
                "titulo": _("Notas recebidas ainda não lançadas"),
                "quantidade": len(nao_lancadas),
                "bloqueante": True,
                "detalhe": _(
                    "Notas emitidas contra o CNPJ desta empresa nesta "
                    "competência que não viraram lançamento, somando "
                    "%s. Fechar assim deixa o crédito de PIS/COFINS por "
                    "aproveitar e infla o resultado com despesa que "
                    "existiu e não foi registrada.\n\n"
                    "Lance as que forem da operação; marque como "
                    "ignoradas, com motivo, as que não forem."
                ) % self._gz_moeda(valor),
                "action": self._gz_action(
                    "gz.nfe.recebida", nao_lancadas.ids,
                    _("Notas não lançadas")),
            })

        # ---- 6. Transferência entre estabelecimentos sem par ---------
        #
        # A conta de liquidez é COMPARTILHADA pelas cinco empresas: uma
        # transferência lança débito numa e crédito noutra, e as duas se
        # anulam na consolidação.
        #
        # Elas não são reconciliadas — estão em empresas distintas e o
        # Odoo não as liga. O que garante a coerência é justamente o
        # saldo consolidado ZERAR. Se não zerar, um dos lados não foi
        # lançado: o dinheiro saiu de uma empresa e não entrou em
        # nenhuma, ou entrou sem ter saído.
        #
        # É verificação CONSOLIDADA por natureza: olhar uma empresa só
        # mostraria um saldo aberto que é normal — a contrapartida está
        # na outra.
        # Por NOME e não por código: no Odoo 19 o `code` é computado a
        # partir da empresa do contexto (`code_mapping_ids`), e uma
        # busca sem contexto devolve vazio em silêncio — a verificação
        # simplesmente não apareceria.
        #
        # C27 (09/10/2026): TODAS as contas de trânsito, não uma. Com
        # `limit=1` a soma valia só se a conta fosse a mesma nas cinco
        # empresas; com uma conta por empresa, a verificação somava uma
        # perna só e acusava (ou escondia) descasamento que não existia.
        # Agora: a conta de transferência de cada empresa
        # (`transfer_account_id`) e as que têm o nome da 1.01.01.12.00.
        Conta = self.env["account.account"].sudo()
        conta_liquidez = Conta.search(
            [("name", "=", "Transferência de liquidez")])
        conta_liquidez |= self.env["res.company"].sudo().search(
            []).mapped("transfer_account_id")
        if conta_liquidez:
            Item = self.env["account.move.line"].sudo()
            itens = Item.search([
                ("account_id", "in", conta_liquidez.ids),
                ("date", ">=", inicio), ("date", "<=", fim),
                ("parent_state", "=", "posted"),
            ])
            saldo = sum(itens.mapped("balance"))
            descasado = abs(saldo) > 0.01
            verificacoes.append({
                "codigo": "liquidez_descasada",
                "titulo": _("Transferência entre estabelecimentos "
                            "sem contrapartida"),
                "quantidade": 1 if descasado else 0,
                "bloqueante": descasado,
                "detalhe": _(
                    "A conta de trânsito entre estabelecimentos fechou o "
                    "período com saldo de %(saldo)s, somando as cinco "
                    "empresas. Ela deveria zerar: cada transferência "
                    "lança débito numa empresa e crédito na outra.\n\n"
                    "Saldo diferente de zero significa que uma das "
                    "pernas não foi lançada — dinheiro que saiu de uma "
                    "empresa e não entrou em nenhuma, ou o contrário. "
                    "São %(n)s lançamento(s) no período."
                ) % {"saldo": self._gz_moeda(saldo), "n": len(itens)}
                if descasado else _(
                    "As transferências entre estabelecimentos estão "
                    "casadas: a conta de trânsito zerou no período."),
                "action": self._gz_action(
                    "account.move.line", itens.ids,
                    _("Transferências entre estabelecimentos"))
                if descasado else False,
            })

        return verificacoes

    def _gz_moeda(self, valor):
        """Formato brasileiro, para o detalhe ser lido sem esforço."""
        return "R$ %s" % ("%.2f" % (valor or 0.0)).replace(
            ".", "@").replace(",", ".").replace("@", ",")

    @api.model
    def _gz_action(self, modelo, ids, nome):
        if not ids:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": nome,
            "res_model": modelo,
            "domain": [("id", "in", ids)],
            "view_mode": "list,form",
            "target": "current",
        }

    # ------------------------------------------------------------------
    # Resumo
    # ------------------------------------------------------------------
    @api.depends("ano", "mes", "company_id", "state")
    def _compute_resumo(self):
        for rec in self:
            try:
                verificacoes = rec._gz_verificacoes()
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "GZ fechamento: falha ao montar verificações: %s", exc)
                rec.resumo_html = _(
                    "<p>Não foi possível montar a lista de verificações. "
                    "Veja o log do servidor.</p>")
                rec.pendencias_bloqueantes = 0
                rec.pendencias_totais = 0
                continue

            pendentes = [v for v in verificacoes if v["quantidade"]]
            rec.pendencias_totais = len(pendentes)
            rec.pendencias_bloqueantes = len(
                [v for v in pendentes if v["bloqueante"]])
            rec.resumo_html = rec._gz_montar_html(verificacoes)

    def _gz_montar_html(self, verificacoes):
        self.ensure_one()
        linhas = []
        for v in verificacoes:
            if v["quantidade"]:
                cor = "danger" if v["bloqueante"] else "warning"
                icone = "✕" if v["bloqueante"] else "!"
                rotulo = (_("impede o fechamento") if v["bloqueante"]
                          else _("revisar"))
            else:
                cor, icone, rotulo = "success", "✓", _("em ordem")
            linhas.append(
                '<tr>'
                '<td class="text-%s" style="width:2em;font-weight:bold;">%s</td>'
                '<td><b>%s</b><br/><span class="text-muted small">%s</span></td>'
                '<td class="text-end" style="white-space:nowrap;">'
                '<span class="badge text-bg-%s">%s</span></td>'
                '<td class="text-muted small" style="white-space:nowrap;">%s</td>'
                '</tr>' % (
                    cor, icone, v["titulo"], v["detalhe"], cor,
                    v["quantidade"], rotulo))
        return (
            '<table class="table table-sm">%s</table>' % "".join(linhas))

    # ------------------------------------------------------------------
    # Ações
    # ------------------------------------------------------------------
    def action_conferir(self):
        """Marca a competência como conferida, sem travar nada.

        Passo intermediário deliberado: quem confere costuma não ser quem
        fecha, e registrar as duas coisas separadamente é o que permite
        saber depois quem viu o quê.
        """
        for rec in self:
            if rec.state != "aberto":
                continue
            rec.write({
                "state": "conferido",
                "data_conferencia": fields.Datetime.now(),
                "conferido_por": self.env.user.id,
            })
            rec.message_post(body=_(
                "Competência conferida com %(b)s pendência(s) bloqueante(s) "
                "e %(t)s no total."
            ) % {"b": rec.pendencias_bloqueantes,
                 "t": rec.pendencias_totais})
        return True

    def _gz_conferir_contador(self):
        """FIN-9 (11/11/2026): fechar e reabrir mexem na trava da EMPRESA
        inteira (`res.company`, gravada com sudo) — é do "Contabilidade:
        Administrador" (`account.group_account_manager`), o mesmo grupo que
        o assistente nativo das datas de bloqueio exige. A regra mora aqui,
        não só no botão (o botão escondido não protege a chamada)."""
        if not (self.env.su or self.env.user.has_group(
                "account.group_account_manager")):
            raise UserError(_(
                "Fechar ou reabrir a competência trava ou destrava a "
                "contabilidade da empresa inteira. Peça a quem é "
                "administrador da contabilidade."))

    @staticmethod
    def _gz_chave(rec):
        """Ano e mês como número: o mês é texto ("9", "10") e comparado
        como texto "9" > "10" — reabrir outubro achava que não havia mês
        fechado antes e destravava setembro (FIN-9)."""
        return rec.ano * 12 + int(rec.mes)

    def _gz_fechados(self):
        """As competências fechadas da mesma empresa, menos esta."""
        self.ensure_one()
        return self.search([
            ("company_id", "=", self.company_id.id),
            ("state", "=", "fechado"), ("id", "!=", self.id)])

    def action_fechar(self):
        """Fecha a competência, recusando enquanto houver bloqueante."""
        self._gz_conferir_contador()
        for rec in self:
            rec._compute_resumo()
            if rec.pendencias_bloqueantes:
                bloqueantes = [
                    v["titulo"] for v in rec._gz_verificacoes()
                    if v["quantidade"] and v["bloqueante"]]
                raise UserError(_(
                    "Não é possível fechar %(comp)s: há %(n)s verificação(ões) "
                    "bloqueante(s).\n\n%(lista)s\n\n"
                    "Bloqueante aqui significa pendência cujo dano não se "
                    "desfaz depois — extrato aberto e lançamento não postado "
                    "produzem demonstrativo errado sem acusar nada."
                ) % {
                    "comp": rec.display_name,
                    "n": rec.pendencias_bloqueantes,
                    "lista": "\n".join("• %s" % t for t in bloqueantes),
                })
            rec.write({
                "state": "fechado",
                "data_fechamento": fields.Datetime.now(),
                "fechado_por": self.env.user.id,
            })
            # TRAVA CONTÁBIL — 06/09/2026; global desde 11/11/2026 (FIN-4).
            #
            # Antes de 06/09, "fechar" só mudava o state. Em 06/09 passou
            # a gravar sale/purchase_lock_date — que no Odoo 19 só valem
            # para diário de venda/compra: extrato, caixa, provisões e
            # folha (bank/cash/general) seguiam aceitando data no mês
            # fechado. Agora grava também fiscalyear_lock_date (a trava
            # global, REVERSÍVEL) no último dia do mês; nunca
            # hard_lock_date (irreversível é decisão do contador, não de
            # um botão). Reabrir recua. Se a trava falhar, nada fecha.
            aviso = rec._gz_aplicar_trava(travar=True)
            rec.message_post(body=_("Competência fechada.") + (
                "<br/>" + aviso if aviso else ""))
        return True

    def action_reabrir(self):
        """Reabre em ordem (FIN-9, decisão do dono Q5): só o ÚLTIMO mês
        fechado. Reabrir agosto com setembro fechado recuaria a trava para
        julho e deixaria setembro "fechado" na tela e destravado."""
        self._gz_conferir_contador()
        for rec in self:
            posteriores = rec._gz_fechados().filtered(
                lambda f, r=rec: self._gz_chave(f) > self._gz_chave(r))
            if posteriores:
                raise UserError(_(
                    "Reabra antes %(meses)s: reabre-se do último mês fechado "
                    "para trás, para nenhum mês aparecer fechado sem a trava.")
                    % {"meses": ", ".join(posteriores.sorted(
                        self._gz_chave, reverse=True).mapped("competencia"))})
            rec.write({"state": "aberto"})
            aviso = rec._gz_aplicar_trava(travar=False)
            rec.message_post(body=_(
                "Competência reaberta por %s.") % self.env.user.name + (
                "<br/>" + aviso if aviso else ""))
        return True

    def _gz_aplicar_trava(self, travar):
        """Grava ou recua a trava da empresa: fiscalyear_lock_date (global,
        reversível) + sale/purchase_lock_date, no último dia do mês.

        Grava direto em ``res.company`` (o Odoo valida em
        ``_validate_locks``: a ``hard_lock_date`` nunca recua; trava global
        com extrato não conciliado no período é recusada — o checklist
        mostra isso antes). Antes usava o assistente ``account.lock.date``
        do base_accounting_kit, que não tem a trava global e não está nas
        dependências deste módulo. Falha propaga: fechamento sem trava não
        fica gravado como fechado (FIN-4).

        Reabrir recua para o fim do último mês fechado ANTES deste (a
        ordem é garantida pelo ``action_reabrir``); sem nenhum, tira a trava.
        """
        self.ensure_one()
        if travar:
            ano, mes = self.ano, int(self.mes)
        else:
            anteriores = self._gz_fechados().filtered(
                lambda f: self._gz_chave(f) < self._gz_chave(self))
            anterior = anteriores and max(anteriores, key=self._gz_chave)
            ano, mes = (anterior.ano, int(anterior.mes)) if anterior else (None, None)
        alvo = date(ano, mes, calendar.monthrange(ano, mes)[1]) if ano else False
        self.company_id.sudo().write({
            "fiscalyear_lock_date": alvo,
            "sale_lock_date": alvo,
            "purchase_lock_date": alvo,
        })
        if alvo:
            return _("Contabilidade travada até %s (todos os diários).") \
                % alvo.strftime("%d/%m/%Y")
        return _("Trava contábil removida.")

    @api.model
    def _gz_travar_fechados_existentes(self):
        """Migração 19.0.7.0.0 (FIN-4): os meses fechados ANTES desta versão
        só travaram venda/compra. Para cada empresa, grava a trava global
        até o fim do último mês fechado (se ainda não estiver lá).

        Com extrato não conciliado no período o Odoo recusa
        (`_validate_locks`: RedirectWarning, que não herda de UserError): a
        atualização não para — a empresa fica sem a trava global e a
        competência ganha a nota do que fazer. Devolve {empresa: situação}
        para o log."""
        fechados = self.sudo().search([("state", "=", "fechado")])
        saida = {}
        for empresa in fechados.company_id:
            ultimo = max(fechados.filtered(lambda f, e=empresa: f.company_id == e),
                         key=self._gz_chave)
            ano, mes = ultimo.ano, int(ultimo.mes)
            alvo = date(ano, mes, calendar.monthrange(ano, mes)[1])
            if empresa.fiscalyear_lock_date and empresa.fiscalyear_lock_date >= alvo:
                saida[empresa.name] = "já travada"
                continue
            try:
                with self.env.cr.savepoint():
                    empresa.sudo().write({"fiscalyear_lock_date": alvo})
                saida[empresa.name] = "travada até %s" % alvo.isoformat()
            except (UserError, RedirectWarning) as erro:
                _logger.warning("GZ fechamento: trava global de %s não gravada: %s",
                                empresa.name, erro)
                ultimo.message_post(body=_(
                    "A trava global (todos os diários) não foi gravada na "
                    "atualização de 11/11/2026: o Odoo não trava com extrato "
                    "não conciliado no período. Concilie as linhas, depois "
                    "Reabrir e Fechar esta competência."))
                saida[empresa.name] = "não travada (extrato em aberto)"
        return saida

    @api.model
    def gz_abrir_competencia(self, ano=None, mes=None, company=None):
        """Devolve o registro da competência, criando se não existir."""
        hoje = fields.Date.context_today(self)
        ano = ano or hoje.year
        mes = str(mes or hoje.month)
        company = company or self.env.company
        registro = self.search([
            ("ano", "=", ano), ("mes", "=", mes),
            ("company_id", "=", company.id),
        ], limit=1)
        if not registro:
            registro = self.create({
                "ano": ano, "mes": mes, "company_id": company.id})
        return registro

    @api.model
    def action_competencia_atual(self):
        """Abre o fechamento do mês anterior — que é o que se fecha.

        Ninguém fecha o mês corrente: fecha-se o que terminou. Abrir o mês
        em curso obrigaria o operador a trocar toda vez.
        """
        hoje = fields.Date.context_today(self)
        mes, ano = (12, hoje.year - 1) if hoje.month == 1 else (
            hoje.month - 1, hoje.year)
        registro = self.gz_abrir_competencia(ano=ano, mes=mes)
        return {
            "type": "ir.actions.act_window",
            "name": _("Fechamento do Mês"),
            "res_model": self._name,
            "res_id": registro.id,
            "view_mode": "form",
            "target": "current",
        }
