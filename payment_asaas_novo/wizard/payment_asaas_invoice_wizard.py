# -*- coding: utf-8 -*-
from datetime import date

from odoo import _, fields, models
from odoo.exceptions import UserError


class PaymentAsaasInvoiceWizard(models.TransientModel):
    _name = "payment.asaas.invoice.wizard"
    _description = "Wizard - Emitir Nota Fiscal Asaas"

    charge_id = fields.Many2one("payment.asaas.charge", string="Cobrança", required=True)
    provider_id = fields.Many2one(
        "payment.provider", string="Provedor", related="charge_id.provider_id", store=True,
    )
    description = fields.Text(string="Descrição do Serviço", required=True)
    observations = fields.Text(string="Observações")
    value = fields.Float(string="Valor", required=True)
    deductions = fields.Float(string="Deduções")
    effective_date = fields.Date(
        string="Data de emissão", required=True,
        # `context_today`: emissao datada no dia do servidor sairia com
        # a data de amanha para quem opera a noite.
        default=lambda self: fields.Date.context_today(self),
        help="Se for hoje, a nota é emitida em até 15 minutos. Se for uma "
             "data futura, fica agendada até lá.",
    )
    retain_iss = fields.Boolean(string="Reter ISS")
    iss_percent = fields.Float(string="Alíquota ISS (%)")
    municipal_service_search = fields.Char(
        string="Buscar serviço municipal",
        help="Digite parte da descrição e clique em 'Buscar Serviços' para "
             "encontrar o código correto do seu município.",
    )
    municipal_service_id = fields.Char(
        string="Código do serviço (API)",
        help="Preenchido ao escolher um resultado da busca — ou informe "
             "manualmente se seu município usa o Portal Nacional.",
    )
    municipal_service_name = fields.Char(
        string="Nome do serviço",
        help="Ex: 'Análise e desenvolvimento de sistemas'. Usado se o "
             "código não vier com um nome amigável.",
    )
    municipal_service_options = fields.Text(
        string="Resultados da busca", readonly=True,
    )

    def action_search_municipal_services(self):
        self.ensure_one()
        client = self.provider_id._get_asaas_client()
        data = client.list_municipal_services(description=self.municipal_service_search or None)
        items = data.get("data") or []
        if not items:
            self.municipal_service_options = _(
                "Nenhum serviço encontrado. Seu município pode não "
                "disponibilizar essa lista — nesse caso, informe o código "
                "manualmente com base no Portal Nacional (consulte seu contador)."
            )
        else:
            lines = [
                f"{item.get('id')} — {item.get('description')}"
                for item in items[:30]
            ]
            self.municipal_service_options = "\n".join(lines)
        return {
            "type": "ir.actions.act_window",
            "res_model": "payment.asaas.invoice.wizard",
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_schedule_invoice(self):
        self.ensure_one()
        if not self.municipal_service_id:
            raise UserError(_(
                "Informe o código do serviço municipal antes de agendar a "
                "nota (busque acima ou digite manualmente)."
            ))
        invoice = self.env["payment.asaas.invoice"].create({
            "provider_id": self.provider_id.id,
            "charge_id": self.charge_id.id,
            "partner_id": self.charge_id.partner_id.id,
            "service_description": self.description,
            "observations": self.observations,
            "value": self.value,
            "deductions": self.deductions,
            "effective_date": self.effective_date,
            "municipal_service_id": self.municipal_service_id,
            "municipal_service_name": self.municipal_service_name,
            "retain_iss": self.retain_iss,
            "iss_percent": self.iss_percent,
        })
        invoice.action_schedule()
        return {
            "type": "ir.actions.act_window",
            "res_model": "payment.asaas.invoice",
            "res_id": invoice.id,
            "view_mode": "form",
            "target": "current",
        }
