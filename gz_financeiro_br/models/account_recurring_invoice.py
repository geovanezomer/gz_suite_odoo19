# -*- coding: utf-8 -*-
"""Contratos de faturamento recorrente.

O que o Accounting Kit já resolve
---------------------------------
``account.recurring.invoice`` gera faturas em intervalo fixo a partir de
uma data de início, com data de término opcional e postagem automática.
A mecânica de repetição está correta e é aproveitada inteira — este
módulo não a reescreve.

O que falta para um contrato brasileiro de serviço
--------------------------------------------------
**Dia fixo de faturamento.** O kit conta intervalos a partir da data de
início: contrato iniciado em 17 de março fatura todo dia 17. Contrato de
consultoria fatura todo dia 5, ou todo dia 20 — o dia é cláusula, não
consequência de quando alguém cadastrou.

**Reajuste anual por índice.** Contrato de doze meses reajusta por IGP-M
ou IPCA no aniversário. Sem isso, ou alguém lembra de editar o valor à
mão todo ano (e esquece), ou o contrato perde valor real em silêncio.
Este módulo não busca o índice — quem publica é o FGV e o IBGE, e chutar
seria pior. Ele avisa que chegou a hora, registra o percentual aplicado e
guarda o histórico.

**Suspensão temporária.** Cliente em férias coletivas, obra parada,
serviço interrompido em negociação. O kit tem "parar" (que encerra) e
não tem "suspender" (que retoma). Encerrar e recadastrar perde o
histórico e a data de aniversário do reajuste.

**Prévia antes de gerar.** Faturamento recorrente errado é descoberto
pelo cliente, não pelo sistema. A prévia mostra o que sairá no próximo
ciclo, com valores e reajustes pendentes, antes de virar documento.

Onde a memória de classificação entra
-------------------------------------
Se a linha do contrato não traz conta contábil, a fatura gerada consulta
``gz.conta.memoria`` como qualquer outra. Contrato recorrente é
justamente o caso em que o mesmo par cliente-serviço se repete todo mês:
depois de três ciclos, a conta se preenche sozinha.
"""
import logging
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


# Teto por rodada. Faturar mil contratos numa passagem é aceitável;
# carregar dez mil em memória de madrugada, não. O que sobra entra na
# rodada seguinte — o domínio continua casando com ele.
GZ_TETO_CRON = 1000

_logger = logging.getLogger(__name__)

INDICES = [
    ("igpm", "IGP-M (FGV)"),
    ("ipca", "IPCA (IBGE)"),
    ("inpc", "INPC (IBGE)"),
    ("fixo", "Percentual fixo"),
    ("manual", "Negociado a cada aniversário"),
]


class GzContratoReajuste(models.Model):
    """Histórico de reajustes aplicados a um contrato.

    Existe como modelo próprio, e não como campo no contrato, porque o
    histórico é o que sustenta uma renegociação: "seu contrato foi
    reajustado três vezes em quatro anos, IGP-M nas duas primeiras e
    negociado na última" é conversa diferente de "o valor é este".
    """

    _name = "gz.contrato.reajuste"
    _description = "Reajuste de contrato recorrente"
    _order = "data desc"

    contrato_id = fields.Many2one(
        "account.recurring.invoice", string="Contrato", required=True,
        ondelete="cascade", index=True)
    data = fields.Date(string="Data", required=True,
                       default=fields.Date.context_today)
    indice = fields.Selection(INDICES, string="Índice", required=True)
    percentual = fields.Float(string="Percentual (%)", required=True,
                              digits=(6, 4))
    valor_anterior = fields.Monetary(
        string="Valor anterior", currency_field="currency_id", readonly=True)
    valor_novo = fields.Monetary(
        string="Valor reajustado", currency_field="currency_id", readonly=True)
    currency_id = fields.Many2one(
        "res.currency", related="contrato_id.currency_id", readonly=True)
    observacao = fields.Char(string="Observação")
    aplicado_por = fields.Many2one(
        "res.users", string="Aplicado por", readonly=True,
        default=lambda s: s.env.user)


class AccountRecurringInvoice(models.Model):
    _inherit = "account.recurring.invoice"

    # ---- Dia fixo de faturamento -------------------------------------
    gz_dia_faturamento = fields.Integer(
        string="Dia do faturamento",
        help="Dia do mês em que a fatura é emitida (1 a 28). Em branco, "
             "vale o comportamento padrão: contar o intervalo a partir da "
             "data de início.\n\n"
             "Limitado a 28 de propósito — dia 30 não existe em fevereiro, "
             "e 'o último dia disponível' faria o contrato faturar em datas "
             "diferentes conforme o mês.",
    )

    # ---- Reajuste -----------------------------------------------------
    gz_reajuste_indice = fields.Selection(
        INDICES, string="Índice de reajuste",
        help="Como o contrato é reajustado no aniversário. Deixe em branco "
             "para contrato sem reajuste.")
    gz_reajuste_percentual_fixo = fields.Float(
        string="Percentual fixo (%)", digits=(6, 4),
        help="Usado quando o índice é 'Percentual fixo'.")
    gz_reajuste_meses = fields.Integer(
        string="Periodicidade do reajuste (meses)", default=12,
        help="Doze meses é o mínimo legal para contratos em geral.")
    gz_data_base_reajuste = fields.Date(
        string="Vigência do valor atual",
        help="Desde quando o valor atual está em vigor. Preencha ao "
             "cadastrar contrato MIGRADO de outro sistema, cujo valor já "
             "vem reajustado.\n\n"
             "Em branco, o cálculo usa a data de início — o que, num "
             "contrato de 2023 cadastrado hoje com o valor já corrigido, "
             "acusaria reajuste vencido no primeiro dia.")
    gz_ultimo_reajuste = fields.Date(
        string="Último reajuste", readonly=True,
        help="Em branco, conta a partir da data de início do contrato.")
    gz_proximo_reajuste = fields.Date(
        string="Próximo reajuste", compute="_compute_proximo_reajuste",
        store=True)
    gz_reajuste_pendente = fields.Boolean(
        string="Reajuste vencido", compute="_compute_proximo_reajuste",
        store=True,
        help="O aniversário passou e o reajuste não foi aplicado.")
    gz_reajuste_ids = fields.One2many(
        "gz.contrato.reajuste", "contrato_id", string="Histórico de reajustes")
    gz_reajuste_count = fields.Integer(compute="_compute_reajuste_count")

    # ---- Suspensão ----------------------------------------------------
    gz_suspenso = fields.Boolean(
        string="Suspenso", copy=False, tracking=True,
        help="Contrato temporariamente sem faturamento, que será retomado. "
             "Diferente de encerrar: preserva o histórico e a data de "
             "aniversário do reajuste.")
    gz_suspenso_motivo = fields.Char(string="Motivo da suspensão", copy=False)
    gz_suspenso_ate = fields.Date(
        string="Suspenso até", copy=False,
        help="Data em que o faturamento é retomado. Em branco, a suspensão "
             "é por prazo indeterminado.")

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends("gz_ultimo_reajuste", "gz_data_base_reajuste", "date_start",
                 "gz_reajuste_indice", "gz_reajuste_meses", "state")
    def _compute_proximo_reajuste(self):
        hoje = fields.Date.context_today(self)
        for rec in self:
            if not rec.gz_reajuste_indice or not rec.gz_reajuste_meses:
                rec.gz_proximo_reajuste = False
                rec.gz_reajuste_pendente = False
                continue
            # A base é a VIGÊNCIA do valor atual, não a data de início.
            #
            # Contrato migrado de outro sistema — iniciado em 2023,
            # cadastrado hoje com o valor JÁ reajustado — aparecia como
            # "reajuste vencido" no primeiro dia, e aplicá-lo cobraria
            # duas vezes o mesmo aumento.
            #
            # A ordem importa: o último reajuste aplicado AQUI manda
            # sobre a data informada no cadastro, que por sua vez manda
            # sobre a data de início.
            base = (rec.gz_ultimo_reajuste or rec.gz_data_base_reajuste
                    or rec.date_start)
            proximo = (base + relativedelta(months=rec.gz_reajuste_meses)
                       if base else False)
            rec.gz_proximo_reajuste = proximo
            rec.gz_reajuste_pendente = bool(
                proximo and proximo <= hoje and rec.state == "running")

    def _compute_reajuste_count(self):
        for rec in self:
            rec.gz_reajuste_count = len(rec.gz_reajuste_ids)

    @api.constrains("gz_dia_faturamento")
    def _check_dia(self):
        for rec in self:
            if rec.gz_dia_faturamento and not (
                    1 <= rec.gz_dia_faturamento <= 28):
                raise ValidationError(_(
                    "O dia do faturamento deve estar entre 1 e 28.\n\n"
                    "O limite existe para que o contrato fature sempre no "
                    "mesmo dia: 29, 30 e 31 não existem em todo mês, e o "
                    "faturamento acabaria oscilando."))

    @api.constrains("gz_suspenso", "gz_suspenso_motivo")
    def _check_suspensao(self):
        for rec in self:
            if rec.gz_suspenso and not rec.gz_suspenso_motivo:
                raise ValidationError(_(
                    "Informe o motivo ao suspender o contrato '%s'.\n\n"
                    "Suspensão sem motivo registrado vira suspensão "
                    "esquecida, e o contrato para de faturar sem que "
                    "ninguém tenha decidido isso."
                ) % (rec.name or ""))

    # ------------------------------------------------------------------
    # Dia fixo
    # ------------------------------------------------------------------
    def _next_date(self, date_ref):
        """Avança um ciclo, respeitando o dia fixo quando houver.

        Sobrescreve o do kit, que apenas soma o intervalo — fazendo o
        contrato faturar no dia em que foi cadastrado, e não no dia
        acordado em cláusula.
        """
        proxima = super()._next_date(date_ref)
        # Só para ciclo MENSAL ou ANUAL.
        #
        # `replace(day=...)` rodava para qualquer `interval_type`, e um
        # contrato SEMANAL com "dia 5" passava a faturar sempre no dia 5
        # do mês — deixando de ser semanal sem que nada avisasse. Dia
        # fixo só faz sentido onde o ciclo tem dia; em semana e dia, a
        # data de referência já é a regra.
        if (self.gz_dia_faturamento and proxima
                and self.interval_type in ("months", "years")):
            proxima = proxima.replace(day=self.gz_dia_faturamento)
        return proxima

    # ------------------------------------------------------------------
    # Suspensão
    # ------------------------------------------------------------------
    def gz_suspenso_hoje(self):
        """A suspensão está vigente neste momento?"""
        self.ensure_one()
        if not self.gz_suspenso:
            return False
        if (self.gz_suspenso_ate
                and self.gz_suspenso_ate < fields.Date.context_today(self)):
            return False
        return True

    def action_suspender(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Suspender contrato"),
            "res_model": "gz.contrato.suspender.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_contrato_id": self.id},
        }

    def action_retomar(self):
        for rec in self:
            rec.write({
                "gz_suspenso": False,
                "gz_suspenso_motivo": False,
                "gz_suspenso_ate": False,
            })
            # O período suspenso não é faturado retroativamente: se o
            # serviço não foi prestado, não há o que cobrar. A próxima
            # fatura sai no ciclo seguinte.
            hoje = fields.Date.context_today(rec)
            if rec.date_next and rec.date_next < hoje:
                proxima = rec.date_next
                for _i in range(500):
                    if proxima >= hoje:
                        break
                    proxima = rec._next_date(proxima)
                rec.date_next = proxima
        return True

    @api.model
    def _gz_cron_retomar_suspensos(self):
        """Retoma contratos cuja suspensão expirou."""
        hoje = fields.Date.context_today(self)
        vencidos = self.search([
            ("gz_suspenso", "=", True),
            ("gz_suspenso_ate", "!=", False),
            ("gz_suspenso_ate", "<", hoje),
        ], order="gz_suspenso_ate asc, id asc", limit=GZ_TETO_CRON)
        for contrato in vencidos:
            _logger.info("GZ contratos: retomando '%s' (suspensão até %s).",
                         contrato.name, contrato.gz_suspenso_ate)
        vencidos.action_retomar()
        return True

    # ------------------------------------------------------------------
    # Reajuste
    # ------------------------------------------------------------------
    def action_reajustar(self):
        self.ensure_one()
        if not self.gz_reajuste_indice:
            raise UserError(_(
                "Este contrato não tem índice de reajuste configurado."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Reajustar contrato"),
            "res_model": "gz.contrato.reajuste.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_contrato_id": self.id},
        }

    def gz_aplicar_reajuste(self, percentual, observacao=None):
        """Aplica o percentual às linhas e registra no histórico.

        O percentual vem de fora — este módulo não busca índice. IGP-M e
        IPCA são publicados por FGV e IBGE, e um valor chutado num
        contrato produz cobrança indevida que ninguém percebe até o
        cliente conferir.
        """
        self.ensure_one()
        if not percentual:
            raise UserError(_("Informe o percentual do reajuste."))
        if not self.line_ids:
            # Registrar reajuste de contrato vazio criaria histórico de
            # 0,00 para 0,00 — dado que confunde numa renegociação futura.
            raise UserError(_(
                "O contrato '%s' não tem linhas. Não há o que reajustar."
            ) % (self.name or ""))

        anterior = sum(
            l.quantity * l.price_unit for l in self.line_ids)
        fator = 1 + (percentual / 100.0)
        for linha in self.line_ids:
            linha.price_unit = round(linha.price_unit * fator, 2)
        novo = sum(l.quantity * l.price_unit for l in self.line_ids)

        hoje = fields.Date.context_today(self)
        self.env["gz.contrato.reajuste"].create({
            "contrato_id": self.id,
            "data": hoje,
            "indice": self.gz_reajuste_indice,
            "percentual": percentual,
            "valor_anterior": anterior,
            "valor_novo": novo,
            "observacao": observacao,
        })
        self.gz_ultimo_reajuste = hoje
        return True

    @api.model
    def _gz_cron_avisar_reajustes(self):
        """Cria tarefa para os contratos cujo reajuste venceu.

        Avisa, não aplica. Aplicar exige o índice do período, que é dado
        externo — e reajustar sozinho com um número desatualizado seria
        cobrar valor errado sem que ninguém tivesse decidido.
        """
        pendentes = self.search([
            ("gz_reajuste_pendente", "=", True),
            ("state", "=", "running"),
        ], limit=GZ_TETO_CRON)
        modelo_id = self.env["ir.model"]._get_id(self._name)
        tipo = self.env.ref("mail.mail_activity_data_todo")

        criadas = 0
        for contrato in pendentes:
            ja_tem = self.env["mail.activity"].search_count([
                ("res_model_id", "=", modelo_id),
                ("res_id", "=", contrato.id),
                ("activity_type_id", "=", tipo.id),
            ])
            if ja_tem:
                continue
            self.env["mail.activity"].create({
                "res_model_id": modelo_id,
                "res_id": contrato.id,
                "activity_type_id": tipo.id,
                "summary": _("Reajuste vencido: %s") % contrato.name,
                "note": _(
                    "<p>O contrato <b>%(nome)s</b> de %(cliente)s completou "
                    "%(meses)s meses em %(data)s e o reajuste não foi "
                    "aplicado.</p>"
                    "<p>Índice acordado: <b>%(indice)s</b>. Consulte o "
                    "acumulado do período e aplique pelo botão "
                    "<i>Reajustar</i>.</p>"
                ) % {
                    "nome": contrato.name,
                    "cliente": contrato.partner_id.display_name,
                    "meses": contrato.gz_reajuste_meses,
                    "data": contrato.gz_proximo_reajuste,
                    "indice": dict(INDICES).get(
                        contrato.gz_reajuste_indice, "—"),
                },
                # create_uid pode estar desativado (funcionário que saiu):
                # tarefa atribuída a usuário inativo não aparece na caixa
                # de ninguém, e o reajuste some sem que nada acuse.
                "user_id": (
                    contrato.create_uid.id
                    if contrato.create_uid and contrato.create_uid.active
                    else self.env.user.id),
                "date_deadline": fields.Date.context_today(self),
            })
            criadas += 1

        if criadas:
            _logger.info(
                "GZ contratos: %s aviso(s) de reajuste criado(s).", criadas)
        return True

    # ------------------------------------------------------------------
    # Geração
    # ------------------------------------------------------------------
    def gz_previa(self):
        """O que sairá no próximo ciclo, sem gerar documento.

        Faturamento recorrente errado costuma ser descoberto pelo cliente,
        não pelo sistema. A prévia é a chance de ver antes.
        """
        self.ensure_one()
        return {
            "contrato": self.name,
            "cliente": self.partner_id.display_name,
            "proxima_fatura": str(self.date_next or ""),
            "suspenso": self.gz_suspenso_hoje(),
            "motivo_suspensao": self.gz_suspenso_motivo or "",
            "reajuste_pendente": self.gz_reajuste_pendente,
            "proximo_reajuste": str(self.gz_proximo_reajuste or ""),
            "valor": sum(l.quantity * l.price_unit for l in self.line_ids),
            "linhas": [{
                "descricao": l.name or (l.product_id.display_name or ""),
                "quantidade": l.quantity,
                "preco": l.price_unit,
                "conta": l.account_id.display_name or _("(a definir)"),
            } for l in self.line_ids],
        }

    def action_view_reajustes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Reajustes de %s") % self.name,
            "res_model": "gz.contrato.reajuste",
            "view_mode": "list,form",
            "domain": [("contrato_id", "=", self.id)],
        }

    # ------------------------------------------------------------------
    # Robustez do motor de geração
    #
    # As três correções abaixo são feitas por herança, não editando o
    # base_accounting_kit: ele é módulo de terceiro e uma atualização
    # sobrescreveria qualquer patch aplicado lá dentro.
    # ------------------------------------------------------------------

    @api.model
    def _cron_generate_invoices(self):
        """Gera as faturas devidas isolando cada contrato.

        Por que sobrescrever: o cron do kit percorre os templates num laço
        nu, sem try. Como ``_generate_due`` cria account.move E escreve
        date_next na mesma transação, um único contrato com problema
        (conta contábil faltando, período travado, imposto mal
        configurado) derruba a corrida inteira e faz ROLLBACK dos
        contratos que já haviam sido gerados antes dele.

        O sintoma é ausência. Ninguém abre o sistema e vê "faltou
        fatura" — você descobre pelo cliente que não recebeu, ou pelo
        caixa no fechamento. É o pior tipo de falha: silenciosa e
        atrasada.

        O savepoint é essencial e o try sozinho não bastaria: se o erro
        veio do banco, o cursor fica abortado e todos os contratos
        seguintes falham em cascata, com o log culpando o contrato
        errado. Mesmo tratamento já aplicado nos crons de cobrança e de
        NF-e recebidas.
        """
        hoje = fields.Date.context_today(self)
        # TETO por rodada, do vencimento mais ANTIGO para o mais novo.
        #
        # Contrato atrasado precisa faturar antes do que vence hoje: se o
        # cron ficou dias sem rodar, é o acúmulo que tem de sair
        # primeiro. Sem ordem explícita o corte seria por id, que é a
        # ordem de cadastro e não diz nada sobre urgência.
        contratos = self.search([
            ("state", "=", "running"),
            ("date_next", "!=", False),
            ("date_next", "<=", hoje),
        ], order="date_next asc, id asc", limit=GZ_TETO_CRON)

        geradas = falhas = 0
        for contrato in contratos:
            try:
                with self.env.cr.savepoint():
                    moves = contrato._generate_due()
                geradas += len(moves)
            except Exception as exc:  # noqa: BLE001
                falhas += 1
                _logger.warning(
                    "GZ recorrente: falha ao gerar '%s' (cliente %s): %s",
                    contrato.name, contrato.partner_id.display_name, exc)
                # O contrato fica marcado para quem for revisar; o
                # rollback do savepoint desfez a fatura pela metade, mas
                # não pode desfazer o registro do problema, senão a falha
                # volta a ser invisível.
                contrato._gz_registrar_falha_geracao(exc)

        _logger.info(
            "GZ recorrente: %s contrato(s) avaliado(s), %s fatura(s) "
            "gerada(s), %s falha(s).", len(contratos), geradas, falhas)
        return True

    def _gz_registrar_falha_geracao(self, exc):
        """Deixa a falha visível no contrato, fora do savepoint revertido."""
        self.ensure_one()
        try:
            self.message_post(body=_(
                "⚠️ Falha ao gerar a fatura deste ciclo: %s\n\n"
                "O contrato continua ativo e a próxima execução tentará "
                "de novo. Corrija a causa antes.", str(exc)[:500],
            ), message_type="comment", subtype_xmlid="mail.mt_note")
        except Exception:  # noqa: BLE001
            _logger.exception(
                "GZ recorrente: não foi possível registrar a falha em '%s'.",
                self.name)

    def _gz_defaults_fatura(self):
        """Valores que o kit não leva do cliente para a fatura.

        O move_vals do kit tem seis chaves e ignora posição fiscal,
        condição de pagamento e origem. As consequências não são
        cosméticas:

        - sem ``fiscal_position_id`` os impostos saem errados, e no
          Brasil isso é NFS-e recusada pela prefeitura;
        - sem ``invoice_payment_term_id`` o vencimento vira a própria
          data de emissão, e aí a régua do gz_cobranca_br enxerga a
          fatura como atrasada no dia em que nasceu — o cliente recebe
          cobrança de uma fatura emitida hoje;
        - sem ``invoice_origin`` a fatura não diz de que contrato veio,
          o que só incomoda quando alguém precisa auditar.

        Por que via contexto e não corrigindo a fatura depois: o kit
        chama ``action_post()`` DENTRO do _create_invoice quando
        auto_post está ligado. O super() devolve a fatura já lançada, e
        posição fiscal não é gravável em documento lançado — a correção
        posterior falharia justamente nos contratos configurados para
        postar sozinhos, que são a maioria.

        As chaves ``default_*`` são aplicadas pelo create do Odoo apenas
        aos campos que o vals não traz. Se um dia o kit passar a mandá-
        los, o valor dele prevalece e isto vira inofensivo.
        """
        self.ensure_one()
        parceiro = self.partner_id
        defaults = {"default_invoice_origin": self.name}

        posicao = self.env["account.fiscal.position"].with_company(
            self.company_id)._get_fiscal_position(parceiro)
        if posicao:
            defaults["default_fiscal_position_id"] = posicao.id

        termo = (parceiro.property_supplier_payment_term_id
                 if self.move_type in ("in_invoice", "in_refund")
                 else parceiro.property_payment_term_id)
        if termo:
            defaults["default_invoice_payment_term_id"] = termo.id

        return defaults

    def _gz_fatura_ja_existe(self, invoice_date):
        """Já há fatura deste contrato para esta data?

        Sem esta guarda, o cron e o botão "Gerar agora" rodando juntos
        produzem duas faturas do mesmo ciclo — e o mesmo acontece se o
        cron for reexecutado depois de uma falha parcial. O campo
        recurring_invoice_id existia no account.move desde sempre, mas
        ninguém o consultava antes de criar.

        Inclui rascunhos e canceladas de propósito: fatura cancelada do
        ciclo foi uma decisão de alguém, e regerar por trás dessa decisão
        é justamente o que não queremos.
        """
        self.ensure_one()
        return bool(self.env["account.move"].search_count([
            ("recurring_invoice_id", "=", self.id),
            ("invoice_date", "=", invoice_date),
        ], limit=1))

    def _generate_due(self):
        """Não gera nada enquanto o contrato estiver suspenso.

        A checagem de suspensão vem do requisito de negócio; a de
        duplicidade é a guarda descrita em _gz_fatura_ja_existe.
        """
        self.ensure_one()
        if self.gz_suspenso_hoje():
            return self.env["account.move"]

        if self.date_next and self._gz_fatura_ja_existe(self.date_next):
            _logger.warning(
                "GZ recorrente: '%s' já tem fatura em %s — avançando o "
                "ciclo sem gerar duplicata.", self.name, self.date_next)
            self.date_next = self._next_date(self.date_next)
            return self.env["account.move"]

        # Os defaults viajam no contexto e são consumidos pelo create do
        # account.move lá dentro do kit — inclusive quando ele posta a
        # fatura na sequência, porque já estão aplicados antes disso.
        contrato = self.with_context(**self._gz_defaults_fatura())
        return super(AccountRecurringInvoice, contrato)._generate_due()
