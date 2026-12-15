# -*- coding: utf-8 -*-
"""Bloqueio de cobrança por fatura e registro do nível enviado.

O kit grava o nível de cobrança no **parceiro**. Isso funciona enquanto o
cliente tem uma dívida só. Com duas de idades diferentes — uma de 5 dias e
outra de 60 —, ``_max_overdue_days`` devolve 60, o nível avança para o
último degrau, e a dívida nova pula direto para a cobrança dura.

Aqui registramos o nível **também** na fatura. Não corrige o cálculo do
kit, mas torna auditável o que foi enviado para qual dívida, e é a base
da migração futura para régua por título.

E acrescenta o que faltava por completo: suspender a cobrança de uma
fatura específica.
"""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Teto por rodada do cron deste arquivo. `search` sem `limit` carrega a
# tabela inteira: numa base com anos de histórico isso estoura de
# madrugada, e o sintoma é o cron parar — não um erro visível. O que
# sobra entra na rodada seguinte, porque o domínio continua casando.
GZ_TETO_CRON = 500


class AccountMove(models.Model):
    _inherit = "account.move"

    gz_cobranca_bloqueada = fields.Boolean(
        string="Suspender cobrança",
        copy=False,
        tracking=True,
        help="Enquanto marcado, esta fatura não entra na régua de cobrança "
             "automática. Use para negociação em andamento, promessa de "
             "pagamento com data ou fatura em disputa.",
    )
    gz_cobranca_motivo = fields.Char(
        string="Motivo da suspensão",
        copy=False,
        tracking=True,
        help="Obrigatório ao suspender. Bloqueio sem motivo registrado é "
             "bloqueio que ninguém revisa depois.",
    )
    gz_cobranca_ate = fields.Date(
        string="Suspender até",
        copy=False,
        tracking=True,
        help="Data em que a suspensão expira e a fatura volta à régua. "
             "Em branco, a suspensão é por tempo indeterminado — que é "
             "raramente o que se quer.",
    )
    gz_followup_level_id = fields.Many2one(
        "followup.line",
        string="Nível de cobrança",
        readonly=True,
        copy=False,
        help="Último nível da régua enviado por causa desta fatura.",
    )
    gz_followup_data = fields.Date(
        string="Última cobrança", readonly=True, copy=False)

    @api.constrains("gz_cobranca_bloqueada", "gz_cobranca_motivo")
    def _check_gz_cobranca_motivo(self):
        for move in self:
            if move.gz_cobranca_bloqueada and not move.gz_cobranca_motivo:
                raise ValidationError(_(
                    "Informe o motivo ao suspender a cobrança da fatura "
                    "%s.\n\nSuspensão sem motivo vira suspensão permanente "
                    "por esquecimento — e a dívida some da régua sem que "
                    "ninguém tenha decidido isso."
                ) % (move.name or ""))

    def gz_cobranca_suspensa_hoje(self):
        """A cobrança desta fatura está suspensa neste momento?"""
        self.ensure_one()
        if not self.gz_cobranca_bloqueada:
            return False
        if self.gz_cobranca_ate and self.gz_cobranca_ate < fields.Date.context_today(self):
            return False  # a suspensão expirou
        return True


    # ------------------------------------------------------------------
    # Nível de cobrança desta fatura
    # ------------------------------------------------------------------
    def _gz_proximo_nivel(self):
        """O próximo degrau da régua devido por ESTA fatura.

        Recordset vazio quando não há nada a cobrar: fatura em dia,
        suspensa, ou já cobrada no degrau mais alto que o atraso dela
        alcança.

        É a substituição do cálculo do kit, que derivava o degrau do maior
        atraso do **conjunto** de dívidas do cliente. Aqui cada fatura
        carrega o próprio relógio.
        """
        self.ensure_one()
        if self.gz_cobranca_suspensa_hoje():
            return self.env["followup.line"]

        vencimento = self.invoice_date_due or self.date
        if not vencimento:
            return self.env["followup.line"]
        atraso = (fields.Date.context_today(self) - vencimento).days
        if atraso <= 0:
            return self.env["followup.line"]

        # Ordenado por delay E por id: a suíte pegou o caso de duas
        # réguas na mesma empresa — o kit não impede — em que o primeiro
        # degrau vinha de uma e o segundo de outra, produzindo escalada
        # que pulava níveis.
        #
        # Ordenar por delay resolve a maior parte; o id como desempate
        # torna o resultado determinístico quando duas linhas têm o mesmo
        # prazo, que é o caso de configuração duplicada.
        niveis = self.env["followup.line"].search(
            [("followup_id.company_id", "=", self.company_id.id)],
            order="delay, id",
        )
        alcancados = niveis.filtered(lambda n: n.delay <= atraso)
        if not alcancados:
            return self.env["followup.line"]

        if not self.gz_followup_level_id:
            return alcancados[0]

        # Já cobrada em algum degrau: o próximo é o primeiro acima dele.
        acima = alcancados.filtered(
            lambda n: n.delay > self.gz_followup_level_id.delay)
        return acima[0] if acima else self.env["followup.line"]

    def _gz_dias_de_atraso(self):
        """Dias de atraso desta fatura, ou zero se em dia."""
        self.ensure_one()
        vencimento = self.invoice_date_due or self.date
        if not vencimento:
            return 0
        return max(0, (fields.Date.context_today(self) - vencimento).days)

    @api.model
    def _gz_cron_expirar_suspensoes(self):
        """Desmarca as suspensões cujo prazo venceu.

        Sem isto, o campo de data seria decorativo: a fatura voltaria à
        régua (porque ``gz_cobranca_suspensa_hoje`` respeita a data) mas
        continuaria exibida como suspensa na tela, e ninguém confiaria no
        que está vendo.
        """
        hoje = fields.Date.context_today(self)
        vencidas = self.search([
            ("gz_cobranca_bloqueada", "=", True),
            ("gz_cobranca_ate", "!=", False),
            ("gz_cobranca_ate", "<", hoje),
        ], order="gz_cobranca_ate asc, id asc", limit=GZ_TETO_CRON)
        for move in vencidas:
            move.message_post(body=_(
                "Suspensão de cobrança expirou em %(data)s. Motivo "
                "registrado: %(motivo)s. A fatura volta à régua."
            ) % {"data": move.gz_cobranca_ate,
                 "motivo": move.gz_cobranca_motivo or "—"})
        vencidas.write({"gz_cobranca_bloqueada": False})
        return True

    @api.depends("amount_residual", "move_type", "state", "company_id",
                 "reconciled_payment_ids.state")
    def _compute_payment_state(self):
        """Zera o nível de cobrança quando a fatura é quitada.

        O ``@api.depends`` repete o do nativo de propósito. Chamar
        ``super()`` já preservaria o recálculo hoje, mas o Odoo registra
        as dependências pela decoração da ÚLTIMA definição — e sobrescrita
        sem depends é um caminho onde o campo pode parar de recalcular
        numa versão futura sem aviso.

        Copiado do account_move.py do Odoo 19; se o nativo ganhar uma
        dependência nova, esta lista precisa acompanhar.

        O gancho é o **compute**, não o ``write``. Foi o que a suíte
        revelou: ``payment_state`` é campo computado armazenado — o
        ``account.payment.register`` não o passa em ``write``, ele muda por
        recomputo depois da conciliação. Um ``if "payment_state" in vals``
        nunca disparava, e o nível ficava congelado no último degrau mesmo
        depois de o cliente quitar tudo.

        Consequência prática do defeito: a próxima fatura que atrasasse um
        dia entraria cobrada como caso perdido — exatamente o problema do
        kit que este módulo existe para corrigir.
        """
        super()._compute_payment_state()
        quitadas = self.filtered(
            lambda m: m.gz_followup_level_id
            and (m.payment_state in ("paid", "reversed")
                 or m.state == "cancel"))
        if not quitadas:
            return
        quitadas.gz_followup_level_id = False
        for partner in quitadas.mapped("partner_id"):
            partner._gz_sincronizar_nivel_do_parceiro()
