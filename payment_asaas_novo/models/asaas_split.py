# -*- coding: utf-8 -*-
"""Split de pagamento do Asaas.

**Por que este arquivo existe.** O split é funcionalidade EXCLUSIVA da
API — a documentação é explícita: não pode ser usado nem gerenciado pela
interface web do Asaas. Sem código, não há split nenhum. E o módulo
tinha zero ocorrências da palavra.

## Como funciona, e o que isso obriga na contabilidade

A cobrança nasce na conta de quem prestou o serviço, e o split indica
quanto vai para outra carteira. Ao registrar o recebimento, o Asaas
debita de um lado e credita do outro, automaticamente.

Três regras da API que mudam a modelagem:

**1. O split incide sobre o `netValue`, não sobre o bruto.** Cobrança de
R$ 100 com taxa de boleto de R$ 2 tem base de R$ 98. Contabilizar sobre
o bruto produz diferença todo mês — pequena por operação, relevante no
acumulado, e do tipo que só aparece na conciliação.

**2. Divergência bloqueia o dinheiro, com prazo.** Se o total do split
superar o líquido, o valor é bloqueado e há **2 dias úteis** para
ajustar. Sem ajuste, o bloqueio expira e os splits são CANCELADOS —
o dinheiro fica com o emissor e o repasse não acontece. É dinheiro
parado com relógio correndo, e por isso vira alerta, não linha de log.

**3. Estorno da cobrança estorna o split.** A contabilização precisa
prever a reversão, senão o repasse fica registrado depois de desfeito.

## A contrapartida é configurável, de propósito

Split entre CNPJs do mesmo grupo e split para prestador externo são
contabilizações diferentes: no primeiro a contrapartida é conta corrente
entre empresas, no segundo é fornecedor. Em vez de escolher por você, o
destino carrega a conta contábil e o parceiro — e cada carteira pode ser
de um tipo.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AsaasCarteira(models.Model):
    """Carteira destino de split — o `walletId` do Asaas.

    Cadastro próprio em vez de campo solto na cobrança porque a mesma
    carteira se repete em toda cobrança daquele prestador, e a
    contabilização dela é sempre a mesma. Guardar aqui evita repetir a
    decisão contábil a cada split.
    """

    _name = "asaas.carteira"
    _description = "Carteira Asaas para split de pagamento"
    _order = "name"

    name = fields.Char("Nome", required=True)
    wallet_id = fields.Char(
        "walletId", required=True, index=True,
        help="Identificador da carteira no Asaas. Retornado na criação "
             "de subcontas, ou recuperável pelo endpoint /wallets com a "
             "chave de API da conta destino.",
    )
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda self: self.env.company,
    )

    tipo = fields.Selection(
        [("interna", "Empresa do grupo"),
         ("externa", "Prestador externo")],
        string="Tipo", required=True, default="externa",
        help="Decide a contabilização do repasse.\\n\\n"
             "Empresa do grupo: contrapartida em conta corrente entre "
             "empresas — o dinheiro muda de CNPJ mas não sai do grupo.\\n\\n"
             "Prestador externo: contrapartida em fornecedor — é despesa "
             "de fato.",
    )
    partner_id = fields.Many2one(
        "res.partner", string="Parceiro",
        help="Fornecedor (externo) ou a empresa do grupo (interna).",
    )
    account_id = fields.Many2one(
        "account.account", string="Conta contábil do repasse",
        help="Contrapartida do valor repassado. Sem ela o split é "
             "registrado mas não contabilizado.",
    )
    empresa_destino_id = fields.Many2one(
        "res.company", string="Empresa destino",
        help="Só para carteira interna: qual empresa do grupo recebe.",
    )

    # `models.Constraint` — `_sql_constraints` não é suportado na v19.
    _wallet_unico = models.Constraint(
        "unique(wallet_id, company_id)",
        "Esta carteira já está cadastrada nesta empresa.")

    @api.constrains("tipo", "empresa_destino_id", "partner_id")
    def _check_destino(self):
        """Carteira sem destino identificado não contabiliza.

        Deixar passar produziria split registrado e repasse sem
        contrapartida — o pior dos dois mundos, porque parece que está
        tratado.
        """
        for carteira in self:
            if carteira.tipo == "interna" and not carteira.empresa_destino_id:
                raise UserError(_(
                    "Carteira interna precisa da empresa destino: é ela "
                    "que define a contrapartida do repasse."))
            if carteira.tipo == "externa" and not carteira.partner_id:
                raise UserError(_(
                    "Carteira de prestador externo precisa do parceiro."))

    def name_get(self):
        return [(c.id, "%s (%s)" % (c.name, c.wallet_id[:8]))
                for c in self]


class AsaasSplit(models.Model):
    """Um split de uma cobrança.

    Espelha o registro do Asaas e guarda o vínculo contábil. O `split_id`
    é a chave: é por ele que o webhook `PAYMENT_SPLIT_DONE` identifica
    qual split liquidou, via `additionalInfo.splitId`.
    """

    _name = "asaas.split"
    _description = "Split de pagamento Asaas"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "create_date desc"
    _rec_name = "split_id"

    split_id = fields.Char("ID no Asaas", index=True, copy=False)
    charge_id = fields.Char("Cobrança Asaas", index=True, required=True)
    carteira_id = fields.Many2one(
        "asaas.carteira", string="Carteira destino", required=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda self: self.env.company)

    # Valor fixo OU percentual — a API aceita os dois, inclusive juntos,
    # mas a soma não pode exceder o líquido.
    valor_fixo = fields.Float("Valor fixo", digits=(16, 2))
    percentual = fields.Float("Percentual", digits=(16, 4))
    valor_liquidado = fields.Float(
        "Valor liquidado", digits=(16, 2), readonly=True,
        help="Quanto foi efetivamente repassado, informado pelo Asaas "
             "na liquidação. Pode diferir do configurado quando o "
             "líquido da cobrança muda.",
    )

    estado = fields.Selection(
        [("rascunho", "Rascunho"),
         ("PENDING", "Pendente"),
         ("AWAITING_CREDIT", "Aguardando crédito"),
         ("DONE", "Liquidado"),
         ("CANCELLED", "Cancelado"),
         ("REFUSED", "Recusado"),
         ("REFUNDED", "Estornado"),
         ("BLOQUEADO", "Bloqueado por divergência")],
        default="rascunho", index=True, readonly=True,
    )
    motivo_recusa = fields.Char("Motivo da recusa", readonly=True)
    bloqueado_ate = fields.Date(
        "Prazo para ajuste", readonly=True,
        help="Divergência de split bloqueia o valor e dá 2 dias úteis "
             "para ajustar. Passado o prazo, o split é CANCELADO e o "
             "repasse não acontece.",
    )

    move_id = fields.Many2one(
        "account.move", string="Lançamento do repasse", readonly=True,
        copy=False)

    # ── Contabilização ───────────────────────────────────────────────

    def gz_contabilizar(self):
        """Registra o repasse como lançamento contábil.

        Chamado na liquidação (`PAYMENT_SPLIT_DONE`), nunca antes:
        contabilizar split configurado mas não liquidado registra uma
        obrigação que o Asaas ainda pode recusar ou cancelar.

        O valor usado é o `valor_liquidado` informado pelo Asaas — não o
        configurado. Os dois divergem quando o líquido da cobrança muda
        (taxa diferente, desconto, juros), e o que saiu da conta é o
        primeiro.
        """
        self.ensure_one()
        if self.move_id:
            return self.move_id
        if self.estado != "DONE":
            raise UserError(_(
                "Split ainda não liquidado (estado: %s). Contabilizar "
                "antes registraria um repasse que o Asaas pode recusar."
            ) % self.estado)
        if not self.valor_liquidado:
            raise UserError(_(
                "Split sem valor liquidado informado pelo Asaas. Sem ele "
                "não há o que contabilizar."))

        carteira = self.carteira_id
        if not carteira.account_id:
            raise UserError(_(
                "A carteira '%s' não tem conta contábil de repasse "
                "configurada. Sem ela o split fica registrado e não "
                "contabilizado — que é pior que não registrar."
            ) % carteira.name)

        diario = self._gz_diario()
        conta_asaas = self._gz_conta_asaas()
        move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": diario.id,
            "date": fields.Date.context_today(self),
            "ref": _("Repasse de split Asaas %s") % (self.split_id or ""),
            "company_id": self.company_id.id,
            "line_ids": [
                (0, 0, {
                    "account_id": carteira.account_id.id,
                    "partner_id": carteira.partner_id.id or False,
                    "name": _("Repasse a %s") % carteira.name,
                    "debit": self.valor_liquidado,
                    "credit": 0.0,
                }),
                (0, 0, {
                    "account_id": conta_asaas.id,
                    "name": _("Split da cobrança %s") % self.charge_id,
                    "debit": 0.0,
                    "credit": self.valor_liquidado,
                }),
            ],
        })
        self.move_id = move.id
        return move

    def _gz_diario(self):
        diario = self.env["account.journal"].search([
            ("type", "=", "general"),
            ("company_id", "=", self.company_id.id)], limit=1)
        if not diario:
            raise UserError(_(
                "A empresa %s não tem diário do tipo Diversos.")
                % self.company_id.name)
        return diario

    def _gz_conta_asaas(self):
        """Conta que representa o saldo na Asaas.

        É de onde o repasse sai. Configurada no provider — sem ela, o
        crédito não teria contrapartida e o lançamento não fecharia.
        """
        provider = self.env["payment.provider"].search(
            [("code", "=", "asaas_novo"),
             ("company_id", "=", self.company_id.id)], limit=1)
        conta = getattr(provider, "asaas_account_id", False)
        if not conta:
            raise UserError(_(
                "Configure a conta contábil do saldo Asaas no provedor "
                "de pagamento. É a contrapartida de todo repasse."))
        return conta

    # ── Sincronização com o Asaas ────────────────────────────────────

    @api.model
    def gz_registrar_evento(self, split_id, dados, evento=None):
        """Atualiza o split a partir de um webhook ou consulta.

        Idempotente: o mesmo evento chegando duas vezes não duplica
        lançamento — `gz_contabilizar` devolve o `move_id` existente.
        Isso importa porque o Asaas reenvia eventos quando a fila é
        penalizada.
        """
        split = self.search([("split_id", "=", split_id)], limit=1)
        if not split:
            _logger.info("Asaas split %s desconhecido — evento ignorado.",
                         split_id)
            return False

        estado = (dados.get("status") or "").upper()
        vals = {}
        if estado:
            vals["estado"] = estado
        if dados.get("refusalReason"):
            vals["motivo_recusa"] = dados["refusalReason"]
        if dados.get("totalValue"):
            vals["valor_liquidado"] = float(dados["totalValue"])
        if vals:
            split.write(vals)

        if split.estado == "DONE" and not split.move_id:
            try:
                split.gz_contabilizar()
            except Exception as exc:  # noqa: BLE001
                # Não derruba o webhook — mas também não fica em
                # silêncio, que foi o defeito do `_asaas_finalize_
                # linked_payment`.
                _logger.exception(
                    "Asaas: falha ao contabilizar o split %s", split_id)
                split._gz_alertar(_("Split liquidado e não contabilizado: "
                                    "%s") % str(exc)[:300])
        return split

    def _gz_alertar(self, mensagem):
        """Atividade para o financeiro. Nunca levanta."""
        self.ensure_one()
        try:
            self.activity_schedule(
                "mail.mail_activity_data_todo",
                summary=_("Asaas: split exige atenção"),
                note=mensagem,
            )
        except Exception:  # noqa: BLE001
            _logger.exception("Asaas: falha ao alertar sobre o split %s",
                              self.split_id)
