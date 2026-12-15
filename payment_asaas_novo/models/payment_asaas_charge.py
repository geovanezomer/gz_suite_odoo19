# -*- coding: utf-8 -*-
"""Espelho local das cobranças criadas no Asaas para visualização e gestão."""
import logging
from datetime import date, datetime

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


def _asaas_to_date(value):
    """Normaliza data vinda do Asaas para o formato que o ORM aceita.

    A API devolve ISO (2026-09-16), mas o payload de webhook chega em
    dd/mm/aaaa. Gravar o segundo direto num fields.Date levanta
    ValueError, derruba o webhook e faz o Asaas reenviar em laco.
    """
    if not value:
        return False
    if isinstance(value, (date, datetime)):
        return value
    texto = str(value).strip().replace("T", " ").split(" ")[0]
    if not texto:
        return False
    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    _logger.warning("Asaas: data em formato nao reconhecido: %r", value)
    return False


class PaymentAsaasCharge(models.Model):
    _name = "payment.asaas.charge"
    _description = "Cobrança Asaas"
    _order = "create_date desc"
    _rec_name = "asaas_id"

    provider_id = fields.Many2one("payment.provider", string="Provedor", required=True, ondelete="restrict",
                                  domain=[("code", "=", "asaas_novo")])
    asaas_id = fields.Char(string="ID Cobrança", required=True, index=True, copy=False)
    installment_id = fields.Char(string="ID Parcelamento", index=True)
    subscription_id = fields.Many2one(
        "payment.asaas.subscription", string="Assinatura", ondelete="set null",
        help="Preenchido automaticamente quando esta cobrança foi gerada "
             "por uma assinatura recorrente.",
    )
    invoice_note_ids = fields.One2many(
        "payment.asaas.invoice", "charge_id", string="Notas Fiscais"
    )
    invoice_note_count = fields.Integer(compute="_compute_invoice_note_count")

    @api.depends("invoice_note_ids")
    def _compute_invoice_note_count(self):
        for rec in self:
            rec.invoice_note_count = len(rec.invoice_note_ids)
    partner_id = fields.Many2one("res.partner", string="Cliente")
    customer_asaas_id = fields.Char(string="ID Cliente Asaas")
    transaction_id = fields.Many2one("payment.transaction", string="Transação")
    invoice_id = fields.Many2one("account.move", string="Fatura")
    sale_order_id = fields.Many2one("sale.order", string="Pedido de Venda")

    billing_type = fields.Selection([
        ("BOLETO", "Boleto"),
        ("PIX", "PIX"),
        ("CREDIT_CARD", "Cartão"),
        ("UNDEFINED", "Indefinido"),
    ], string="Forma")
    status = fields.Selection([
        ("PENDING", "Pendente"),
        ("AWAITING_RISK_ANALYSIS", "Aguardando análise"),
        ("APPROVED_BY_RISK_ANALYSIS", "Aprovado em análise"),
        ("AUTHORIZED", "Autorizado"),
        ("CONFIRMED", "Confirmado"),
        ("RECEIVED", "Recebido"),
        ("RECEIVED_IN_CASH", "Recebido em dinheiro"),
        ("OVERDUE", "Vencido"),
        ("REFUND_REQUESTED", "Estorno solicitado"),
        ("REFUNDED", "Estornado"),
        ("CHARGEBACK_REQUESTED", "Chargeback solicitado"),
        ("CHARGEBACK_DISPUTE", "Chargeback em disputa"),
        ("DELETED", "Excluído"),
    ], string="Status", default="PENDING")
    value = fields.Float(string="Valor")
    net_value = fields.Float(string="Valor Líquido")
    original_value = fields.Float(string="Valor Original")
    description = fields.Char(string="Descrição")
    external_reference = fields.Char(string="Referência Externa")
    due_date = fields.Date(string="Vencimento")
    payment_date = fields.Date(string="Data Pagamento")
    installment_count = fields.Integer(string="Nº Parcelas")
    installment_number = fields.Integer(string="Parcela #")
    invoice_url = fields.Char(string="URL Fatura")
    bank_slip_url = fields.Char(string="URL Boleto")
    bank_slip_refund_request_url = fields.Char(
        string="Link de estorno de boleto (cliente preenche)",
        help="Só preenchido quando um estorno de boleto PAGO é solicitado "
             "— a Asaas não devolve o valor na hora, precisa que o "
             "cliente preencha dados bancários e envie documento nesse link.",
    )
    pix_qrcode_payload = fields.Text(string="PIX Copia e Cola")
    pix_qrcode_image = fields.Binary(string="QR Code PIX")
    raw_response = fields.Text(string="Resposta API (debug)")

    _asaas_id_uniq = models.Constraint(
        "unique(asaas_id)", "Já existe uma cobrança com este ID Asaas.",
    )

    # ------------------------------------------------------------------
    @api.model
    def _sync_from_asaas_by_id(self, asaas_id):
        """Busca a cobrança direto na Asaas pelo ID e sincroniza o
        espelho local — usado quando um webhook chega para uma cobrança
        sem payment.transaction associada (ex: gerada por assinatura)."""
        provider = self.env["payment.provider"].search(
            [("code", "=", "asaas_novo"), ("state", "in", ("enabled", "test"))], limit=1
        )
        if not provider:
            return False
        try:
            data = provider._get_asaas_client().get_payment(asaas_id)
        except Exception:  # noqa: BLE001 — não deve derrubar o webhook
            _logger.exception("Falha ao buscar cobrança %s para sincronizar", asaas_id)
            return False
        return self._sync_from_asaas(provider, data)

    def _sync_from_asaas(self, provider, data):
        if not data or not data.get("id"):
            return False
        rec = self.search([("asaas_id", "=", data["id"])], limit=1)
        partner = False
        cust_id = data.get("customer")
        if cust_id:
            partner = self.env["res.partner"]._asaas_por_cliente(cust_id, provider)
        subscription = False
        subscription_asaas_id = data.get("subscription")
        if subscription_asaas_id:
            subscription = self.env["payment.asaas.subscription"].search(
                [("asaas_id", "=", subscription_asaas_id)], limit=1
            )
        vals = {
            "provider_id": provider.id,
            "asaas_id": data.get("id"),
            "installment_id": data.get("installment"),
            "subscription_id": subscription.id if subscription else False,
            "customer_asaas_id": cust_id,
            "partner_id": partner.id if partner else False,
            "billing_type": data.get("billingType"),
            "status": data.get("status"),
            "value": data.get("value") or 0.0,
            "net_value": data.get("netValue") or 0.0,
            "original_value": data.get("originalValue") or 0.0,
            "description": data.get("description"),
            "external_reference": data.get("externalReference"),
            "due_date": _asaas_to_date(data.get("dueDate")),
            "payment_date": _asaas_to_date(
                data.get("paymentDate") or data.get("clientPaymentDate")),
            "invoice_url": data.get("invoiceUrl"),
            "bank_slip_url": data.get("bankSlipUrl"),
            "raw_response": str(data),
        }
        if rec:
            rec.write(vals)
            return rec
        return self.create(vals)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_refresh(self):
        for rec in self:
            client = rec.provider_id._get_asaas_client()
            data = client.get_payment(rec.asaas_id)
            rec._sync_from_asaas(rec.provider_id, data)

    def action_open_invoice_url(self):
        self.ensure_one()
        if not self.invoice_url:
            raise UserError(_("URL da fatura indisponível."))
        return {"type": "ir.actions.act_url", "url": self.invoice_url, "target": "new"}

    def action_load_pix(self):
        for rec in self:
            if rec.billing_type != "PIX":
                continue
            qr = rec.provider_id._get_asaas_client().get_pix_qrcode(rec.asaas_id)
            rec.write({
                "pix_qrcode_payload": qr.get("payload"),
                "pix_qrcode_image": qr.get("encodedImage"),
            })

    def action_open_refund_wizard(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Estornar Cobrança"),
            "res_model": "payment.asaas.refund.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_charge_id": self.id, "default_value": self.value},
        }

    def action_view_refunds(self):
        """Consulta os estornos já solicitados pra esta cobrança na
        Asaas — útil sobretudo pra boleto, cujo estorno não é
        instantâneo (fica PENDING até o cliente preencher o link)."""
        self.ensure_one()
        client = self.provider_id._get_asaas_client()
        data = client.list_refunds(self.asaas_id)
        refunds = data.get("data") or []
        if not refunds:
            message = _("Nenhum estorno solicitado ainda para esta cobrança.")
        else:
            status_labels = {
                "PENDING": _("pendente"), "DONE": _("concluído"), "CANCELLED": _("cancelado"),
            }
            lines = [
                "R$ %.2f — %s" % (
                    r.get("value", 0), status_labels.get(r.get("status"), r.get("status"))
                )
                for r in refunds
            ]
            message = "\n".join(lines)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Estornos desta cobrança"), "message": message, "sticky": True},
        }

    def action_delete_in_asaas(self):
        for rec in self:
            rec.provider_id._get_asaas_client().delete_payment(rec.asaas_id)
            rec.status = "DELETED"

    def action_update_in_asaas(self):
        """Manda pra Asaas as mudanças de valor/vencimento/descrição
        feitas aqui — sem clicar aqui, editar os campos na tela NÃO
        muda nada na Asaas, só o espelho local (e a próxima
        sincronização/webhook sobrescreve de volta, fazendo parecer
        que a edição 'sumiu'). Só funciona pra cobrança ainda não paga."""
        for rec in self:
            if not rec.asaas_id:
                raise UserError(_("Esta cobrança ainda não existe na Asaas."))
            payload = {
                "value": rec.value,
                "dueDate": rec.due_date.isoformat() if rec.due_date else None,
                "description": rec.description or "",
            }
            client = rec.provider_id._get_asaas_client()
            data = client.update_payment(rec.asaas_id, payload)
            rec._sync_from_asaas(rec.provider_id, data)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Asaas"),
                "message": _("Cobrança atualizada."),
                "type": "success",
            },
        }

    def action_open_invoice_note_wizard(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Emitir Nota Fiscal"),
            "res_model": "payment.asaas.invoice.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_charge_id": self.id,
                "default_value": self.value,
                "default_description": self.description,
            },
        }

    def action_view_invoice_notes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Notas Fiscais"),
            "res_model": "payment.asaas.invoice",
            "view_mode": "list,form",
            "domain": [("charge_id", "=", self.id)],
        }
