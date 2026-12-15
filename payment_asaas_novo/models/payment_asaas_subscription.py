# -*- coding: utf-8 -*-
"""Assinaturas Asaas (cobrança recorrente) — espelho local + ações.

Diferente de payment.asaas.charge (uma cobrança avulsa), aqui é o objeto
que GERA cobranças automaticamente em um ciclo (mensal, semanal etc.).
Cada cobrança gerada continua aparecendo normalmente em
payment.asaas.charge, vinculada via subscription_id.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class PaymentAsaasSubscription(models.Model):
    _name = "payment.asaas.subscription"
    _description = "Assinatura Asaas (Recorrência)"
    _order = "create_date desc"
    _rec_name = "description"

    provider_id = fields.Many2one(
        "payment.provider", string="Provedor", required=True, ondelete="restrict",
        domain=[("code", "=", "asaas_novo")],
    )
    asaas_id = fields.Char(string="ID Assinatura", index=True, copy=False, readonly=True)
    partner_id = fields.Many2one("res.partner", string="Cliente", required=True)
    customer_asaas_id = fields.Char(string="ID Cliente Asaas", readonly=True)

    billing_type = fields.Selection([
        ("UNDEFINED", "Cliente escolhe"),
        ("BOLETO", "Boleto"),
        ("PIX", "PIX"),
        ("CREDIT_CARD", "Cartão de Crédito"),
    ], default="UNDEFINED", required=True, string="Forma")
    cycle = fields.Selection([
        ("WEEKLY", "Semanal"),
        ("BIWEEKLY", "Quinzenal"),
        ("MONTHLY", "Mensal"),
        ("QUARTERLY", "Trimestral"),
        ("SEMIANNUALLY", "Semestral"),
        ("YEARLY", "Anual"),
    ], default="MONTHLY", required=True, string="Ciclo")
    value = fields.Float(string="Valor por ciclo", required=True)
    description = fields.Char(string="Descrição", required=True)
    next_due_date = fields.Date(string="Próximo vencimento", required=True)
    end_date = fields.Date(
        string="Encerrar em",
        help="Deixe vazio para assinatura sem prazo final.",
    )
    max_payments = fields.Integer(
        string="Nº máximo de cobranças",
        help="Alternativa a 'Encerrar em' — limita por quantidade de ciclos.",
    )

    status = fields.Selection([
        ("ACTIVE", "Ativa"),
        ("EXPIRED", "Expirada"),
        ("INACTIVE", "Inativa"),
    ], default="ACTIVE", string="Status", readonly=True)

    invoice_id = fields.Many2one("account.move", string="Fatura de origem")
    sale_order_id = fields.Many2one("sale.order", string="Pedido de origem")
    charge_ids = fields.One2many(
        "payment.asaas.charge", "subscription_id", string="Cobranças geradas"
    )
    charge_count = fields.Integer(compute="_compute_charge_count")
    fine_value = fields.Float(string="Multa (%)")
    interest_value = fields.Float(string="Juros (%/mês)")
    discount_value = fields.Float(string="Desconto (R$)")
    discount_due_days = fields.Integer(string="Desconto até (dias antes venc.)")
    raw_response = fields.Text(string="Resposta API (debug)", readonly=True)
    update_pending_payments = fields.Boolean(
        string="Atualizar também cobranças pendentes",
        help="Se marcado, o botão 'Atualizar na Asaas' também aplica as "
             "mudanças nas cobranças já geradas mas ainda não pagas desta "
             "assinatura, não só nas futuras.",
    )

    # ── Nota fiscal automática (uma cobrança nova gera nota sozinha) ──
    invoice_settings_active = fields.Boolean(
        string="Emitir nota fiscal automaticamente", readonly=True,
    )
    invoice_effective_date_period = fields.Selection([
        ("ON_PAYMENT_CONFIRMATION", "Quando a cobrança for paga"),
        ("ON_PAYMENT_DUE_DATE", "No vencimento da cobrança"),
        ("BEFORE_PAYMENT_DUE_DATE", "Dias antes do vencimento"),
        ("ON_DUE_DATE_MONTH", "No 1º dia do mês do vencimento"),
        ("ON_NEXT_MONTH", "No 1º dia do mês seguinte ao vencimento"),
    ], string="Quando emitir")
    invoice_days_before_due_date = fields.Selection([
        ("5", "5 dias antes"), ("10", "10 dias antes"), ("15", "15 dias antes"),
        ("30", "30 dias antes"), ("60", "60 dias antes"),
    ], string="Dias antes do vencimento",
        help="Só usado quando 'Quando emitir' = 'Dias antes do vencimento'.")
    invoice_received_only = fields.Boolean(
        string="Só cobranças recebidas",
        help="Só usado quando 'Quando emitir' = 'No 1º dia do mês seguinte'.",
    )
    invoice_municipal_service_id = fields.Char(string="Código do serviço municipal")
    invoice_municipal_service_code = fields.Char(string="Código de serviço (manual)")
    invoice_service_description = fields.Text(string="Descrição do serviço na nota")

    @api.depends("charge_ids")
    def _compute_charge_count(self):
        for rec in self:
            rec.charge_count = len(rec.charge_ids)

    # ------------------------------------------------------------------
    def _build_payload(self, extra=None):
        self.ensure_one()
        customer_id = self.partner_id._asaas_get_or_create_customer(self.provider_id)
        payload = {
            "customer": customer_id,
            "billingType": self.billing_type,
            "cycle": self.cycle,
            "value": self.value,
            "nextDueDate": self.next_due_date.isoformat(),
            "description": self.description or "",
        }
        if self.end_date:
            payload["endDate"] = self.end_date.isoformat()
        if self.max_payments:
            payload["maxPayments"] = self.max_payments
        if self.fine_value:
            payload["fine"] = {"value": self.fine_value, "type": "PERCENTAGE"}
        if self.interest_value:
            payload["interest"] = {"value": self.interest_value, "type": "PERCENTAGE"}
        if self.discount_value:
            payload["discount"] = {
                "value": self.discount_value,
                "dueDateLimitDays": self.discount_due_days or 0,
                "type": "FIXED",
            }
        # Dados de cartão (creditCard/creditCardHolderInfo), quando
        # enviados, vêm de FORA (wizard) e nunca ficam gravados em campo
        # nenhum deste registro — só passam por aqui, na hora da chamada.
        if extra:
            payload.update(extra)
        return payload

    def action_create_in_asaas(self, credit_card_payload=None):
        for rec in self:
            if rec.asaas_id:
                raise UserError(_("Esta assinatura já foi criada na Asaas."))
            client = rec.provider_id._get_asaas_client()
            data = client.create_subscription(rec._build_payload(extra=credit_card_payload))
            rec.write({
                "asaas_id": data.get("id"),
                "customer_asaas_id": data.get("customer"),
                "status": data.get("status") or "ACTIVE",
                "raw_response": str(data),
            })

    def action_update_in_asaas(self):
        """Manda pra Asaas as mudanças feitas nos campos aqui (valor,
        descrição, próximo vencimento, multa/juros/desconto etc.). Sem
        clicar aqui, editar os campos na tela NÃO muda nada na Asaas —
        só altera o espelho local.

        Por padrão, só afeta cobranças que a assinatura ainda vai gerar
        no futuro. Marque 'Atualizar também cobranças pendentes' pra
        também atualizar as cobranças já geradas mas ainda não pagas."""
        for rec in self:
            if not rec.asaas_id:
                raise UserError(_(
                    "Esta assinatura ainda não foi criada na Asaas — "
                    "use 'Criar na Asaas' primeiro."
                ))
            client = rec.provider_id._get_asaas_client()
            payload = rec._build_payload()
            payload.pop("customer", None)  # cliente não muda numa atualização
            if rec.update_pending_payments:
                payload["updatePendingPayments"] = True
            data = client.update_subscription(rec.asaas_id, payload)
            rec.write({
                "status": data.get("status") or rec.status,
                "raw_response": str(data),
            })
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Asaas"),
                "message": _("Assinatura atualizada."),
                "type": "success",
            },
        }

    def action_refresh(self):
        for rec in self:
            if not rec.asaas_id:
                continue
            client = rec.provider_id._get_asaas_client()
            data = client.get_subscription(rec.asaas_id)
            rec.write({
                "status": data.get("status") or rec.status,
                "raw_response": str(data),
            })
            rec._sync_charges()

    def _sync_charges(self):
        """Busca as cobranças já geradas por esta assinatura na Asaas e
        garante que todas tenham o espelho local correspondente."""
        self.ensure_one()
        if not self.asaas_id:
            return
        client = self.provider_id._get_asaas_client()
        data = client.list_subscription_payments(self.asaas_id, params={"limit": 100})
        Charge = self.env["payment.asaas.charge"]
        for item in (data.get("data") or []):
            charge = Charge._sync_from_asaas(self.provider_id, item)
            if charge and not charge.subscription_id:
                charge.subscription_id = self.id

    def action_view_charges(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Cobranças da Assinatura"),
            "res_model": "payment.asaas.charge",
            "view_mode": "list,form",
            "domain": [("subscription_id", "=", self.id)],
        }

    def action_cancel(self):
        for rec in self:
            if rec.asaas_id:
                rec.provider_id._get_asaas_client().delete_subscription(rec.asaas_id)
            rec.status = "INACTIVE"

    def action_generate_booklet(self):
        self.ensure_one()
        if not self.asaas_id:
            raise UserError(_("Crie a assinatura na Asaas primeiro."))
        client = self.provider_id._get_asaas_client()
        data = client.generate_subscription_booklet(self.asaas_id)
        url = data.get("bankSlipUrl") or data.get("url") or data.get("file")
        if not url:
            raise UserError(_("A Asaas não retornou uma URL para o carnê."))
        return {"type": "ir.actions.act_url", "url": url, "target": "new"}

    def action_open_update_card_wizard(self):
        """Forma RECOMENDADA de trocar o cartão de uma assinatura — sem
        cobrar nada na hora, sem precisar de tokenização habilitada."""
        self.ensure_one()
        if not self.asaas_id:
            raise UserError(_("Crie a assinatura na Asaas primeiro."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Trocar Cartão da Assinatura"),
            "res_model": "payment.asaas.subscription.card.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_subscription_id": self.id},
        }

    def _update_credit_card(self, credit_card_payload):
        """Chamado pelo wizard de troca de cartão — payload nunca fica
        gravado em campo nenhum deste registro."""
        self.ensure_one()
        client = self.provider_id._get_asaas_client()
        data = client.update_subscription_credit_card(self.asaas_id, credit_card_payload)
        self.write({"raw_response": str(data)})

    # ── Nota fiscal automática ────────────────────────────────────────
    def _build_invoice_settings_payload(self):
        self.ensure_one()
        if not self.invoice_effective_date_period:
            raise UserError(_("Escolha quando a nota fiscal deve ser emitida."))
        if not self.invoice_municipal_service_id and not self.invoice_municipal_service_code:
            raise UserError(_("Informe o código do serviço municipal."))
        payload = {
            "effectiveDatePeriod": self.invoice_effective_date_period,
            "serviceDescription": self.invoice_service_description or self.description or "",
        }
        if self.invoice_effective_date_period == "BEFORE_PAYMENT_DUE_DATE":
            if not self.invoice_days_before_due_date:
                raise UserError(
                    _("Informe quantos dias antes do vencimento a nota deve sair.")
                )
            payload["daysBeforeDueDate"] = int(self.invoice_days_before_due_date)
        if self.invoice_effective_date_period == "ON_NEXT_MONTH":
            payload["receivedOnly"] = self.invoice_received_only
        if self.invoice_municipal_service_id:
            payload["municipalServiceId"] = self.invoice_municipal_service_id
        if self.invoice_municipal_service_code:
            payload["municipalServiceCode"] = self.invoice_municipal_service_code
        return payload

    def action_save_invoice_settings(self):
        """Ativa emissão automática de nota fiscal pra toda cobrança
        futura desta assinatura — configura uma vez, vale pra sempre
        (até você desativar).

        Bloqueado enquanto a Focus for o emissor único: é o caminho em
        que o Asaas emite SOZINHO, a cada cobrança, e a duplicidade na
        prefeitura se repete todo mês. Ver
        `payment.asaas.invoice._gz_exigir_emissao_liberada`.
        """
        self.env["payment.asaas.invoice"]._gz_exigir_emissao_liberada()
        for rec in self:
            if not rec.asaas_id:
                raise UserError(_("Crie a assinatura na Asaas primeiro."))
            client = rec.provider_id._get_asaas_client()
            payload = rec._build_invoice_settings_payload()
            if rec.invoice_settings_active:
                client.update_subscription_invoice_settings(rec.asaas_id, payload)
            else:
                client.create_subscription_invoice_settings(rec.asaas_id, payload)
            rec.invoice_settings_active = True
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Asaas"),
                "message": _("Emissão automática de nota fiscal configurada."),
                "type": "success",
            },
        }

    def action_remove_invoice_settings(self):
        for rec in self:
            if rec.asaas_id and rec.invoice_settings_active:
                rec.provider_id._get_asaas_client().remove_subscription_invoice_settings(
                    rec.asaas_id
                )
            rec.invoice_settings_active = False
