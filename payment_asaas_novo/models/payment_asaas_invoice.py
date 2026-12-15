# -*- coding: utf-8 -*-
"""Notas Fiscais (NFS-e) emitidas via Asaas — espelho local + ações."""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .payment_asaas_charge import _asaas_to_date

_logger = logging.getLogger(__name__)

#: Parâmetro que LIBERA a emissão de NFS-e pelo Asaas. Ausente ou "0":
#: bloqueada. Ver `_gz_exigir_emissao_liberada`.
PARAM_NFSE_ASAAS = "payment_asaas_novo.nfse_pelo_asaas"


class PaymentAsaasInvoice(models.Model):
    _name = "payment.asaas.invoice"
    _description = "Nota Fiscal Asaas (NFS-e)"
    _order = "create_date desc"
    _rec_name = "asaas_id"

    provider_id = fields.Many2one(
        "payment.provider", string="Provedor", required=True, ondelete="restrict",
        domain=[("code", "=", "asaas_novo")],
    )
    asaas_id = fields.Char(string="ID Nota Fiscal", index=True, copy=False, readonly=True)
    charge_id = fields.Many2one("payment.asaas.charge", string="Cobrança de origem")
    subscription_id = fields.Many2one("payment.asaas.subscription", string="Assinatura de origem")
    partner_id = fields.Many2one("res.partner", string="Cliente")

    status = fields.Selection([
        ("SCHEDULED", "Agendada"),
        ("SYNCHRONIZED", "Sincronizada c/ Prefeitura"),
        ("AUTHORIZED", "Emitida"),
        ("PROCESSING_CANCELLATION", "Processando cancelamento"),
        ("CANCELED", "Cancelada"),
        ("CANCELLATION_DENIED", "Cancelamento negado"),
        ("ERROR", "Erro"),
    ], default="SCHEDULED", string="Status", readonly=True)

    service_description = fields.Text(string="Descrição do Serviço")
    observations = fields.Text(string="Observações")
    value = fields.Float(string="Valor")
    deductions = fields.Float(string="Deduções")
    effective_date = fields.Date(string="Data de emissão prevista")
    municipal_service_id = fields.Char(string="Código do serviço municipal")
    municipal_service_code = fields.Char(string="Código CNAE/serviço (manual)")
    municipal_service_name = fields.Char(string="Nome do serviço")
    retain_iss = fields.Boolean(string="Reter ISS")
    iss_percent = fields.Float(string="Alíquota ISS (%)")
    pdf_url = fields.Char(string="URL PDF", readonly=True)
    xml_url = fields.Char(string="URL XML", readonly=True)
    number = fields.Char(string="Número da nota", readonly=True)
    validation_code = fields.Char(string="Código de validação", readonly=True)
    error_message = fields.Char(string="Mensagem de erro", readonly=True)
    raw_response = fields.Text(string="Resposta API (debug)", readonly=True)

    _asaas_id_uniq = models.Constraint(
        "unique(asaas_id)", "Já existe uma nota fiscal com este ID Asaas.",
    )

    # ------------------------------------------------------------------
    def _build_payload(self):
        self.ensure_one()
        if not self.charge_id and not self.subscription_id:
            raise UserError(
                _("A nota fiscal precisa estar vinculada a uma cobrança ou "
                  "assinatura de origem.")
            )
        if not self.municipal_service_id and not self.municipal_service_code:
            raise UserError(
                _("Informe o código do serviço municipal (buscado ou "
                  "manual) antes de agendar a nota.")
            )
        payload = {
            "serviceDescription": self.service_description or "",
            "observations": self.observations or "",
            "value": self.value,
            "deductions": self.deductions or 0.0,
            "effectiveDate": self.effective_date.isoformat(),
            "municipalServiceName": (
                self.municipal_service_name or self.service_description or ""
            ),
            "taxes": {
                "retainIss": self.retain_iss,
                "iss": self.iss_percent or 0.0,
            },
        }
        if self.charge_id and self.charge_id.asaas_id:
            payload["payment"] = self.charge_id.asaas_id
        if self.subscription_id and self.subscription_id.asaas_id:
            payload["installment"] = self.subscription_id.asaas_id
        if self.municipal_service_id:
            payload["municipalServiceId"] = self.municipal_service_id
        if self.municipal_service_code:
            payload["municipalServiceCode"] = self.municipal_service_code
        return payload

    # ------------------------------------------------------------------
    # Emissor único
    # ------------------------------------------------------------------
    @api.model
    def _gz_emissao_liberada(self):
        valor = self.env["ir.config_parameter"].sudo().get_param(
            PARAM_NFSE_ASAAS, "0")
        return str(valor).strip().lower() in ("1", "true", "sim")

    @api.model
    def _gz_exigir_emissao_liberada(self):
        """Recusa emitir NFS-e pelo Asaas enquanto a Focus é o emissor.

        **Por que bloquear, e não só avisar (22/09/2026).** A Focus NFe
        é o emissor ÚNICO de documento fiscal da Convsul, por decisão.
        Este módulo trazia três caminhos para o Asaas emitir também:
        agendar, emitir agora, e — o mais perigoso — `invoiceSettings`
        de assinatura, com o qual o próprio Asaas emite a nota a cada
        cobrança, sem ninguém clicar.

        Qualquer um deles, com a Focus ativa, produz a MESMA prestação
        em duas NFS-e na prefeitura: ISS em dobro, cancelamento com
        justificativa, e a Focus sem saber da outra. Não é erro que
        aparece — é nota a mais, descoberta na apuração.

        Cancelar e consultar continuam liberados: são o caminho para
        LIMPAR o que já tiver sido emitido.

        Para voltar a emitir pelo Asaas, uma decisão explícita: o
        parâmetro de sistema `payment_asaas_novo.nfse_pelo_asaas` = 1.
        """
        if not self._gz_emissao_liberada():
            raise UserError(_(
                "A emissão de NFS-e pelo Asaas está bloqueada: a Focus NFe "
                "é o emissor único de documento fiscal. Emitir aqui "
                "também geraria a mesma nota duas vezes na prefeitura.\n\n"
                "Emita pela fatura (Focus). Se a decisão mudou, um "
                "administrador libera em Configurações → Técnico → "
                "Parâmetros do sistema: %s = 1.") % PARAM_NFSE_ASAAS)

    def action_schedule(self):
        self._gz_exigir_emissao_liberada()
        for rec in self:
            if rec.asaas_id:
                raise UserError(_("Esta nota fiscal já foi agendada na Asaas."))
            client = rec.provider_id._get_asaas_client()
            data = client.schedule_invoice(rec._build_payload())
            rec._apply_asaas_data(data)

    def action_refresh(self):
        for rec in self:
            if not rec.asaas_id:
                continue
            client = rec.provider_id._get_asaas_client()
            data = client.get_invoice(rec.asaas_id)
            rec._apply_asaas_data(data)

    def action_issue_now(self):
        """Adianta a emissão de uma nota agendada pra data futura."""
        self._gz_exigir_emissao_liberada()
        for rec in self:
            if not rec.asaas_id:
                raise UserError(_("Agende a nota fiscal primeiro."))
            client = rec.provider_id._get_asaas_client()
            data = client.authorize_invoice(rec.asaas_id)
            rec._apply_asaas_data(data)

    def action_cancel(self):
        for rec in self:
            if not rec.asaas_id:
                rec.status = "CANCELED"
                continue
            client = rec.provider_id._get_asaas_client()
            data = client.cancel_invoice(rec.asaas_id)
            rec._apply_asaas_data(data)

    def action_open_pdf(self):
        self.ensure_one()
        if not self.pdf_url:
            raise UserError(_("PDF ainda não disponível — a nota pode não ter sido emitida."))
        return {"type": "ir.actions.act_url", "url": self.pdf_url, "target": "new"}

    @api.model
    def _gz_status_valido(self, status):
        """Status que o Selection conhece, ou None.

        Gravar valor fora da lista num Selection levanta `ValueError`.
        No webhook isso vira 500, o Asaas reenvia, e o reenvio falha
        igual — laço até a fila ser penalizada. A documentação avisa que
        o payload recebe campos novos; status novo é o mesmo risco.
        """
        validos = dict(self._fields["status"].selection)
        return status if status in validos else None

    def _apply_asaas_data(self, data):
        self.ensure_one()
        self.write({
            "asaas_id": data.get("id") or self.asaas_id,
            "status": self._gz_status_valido(data.get("status"))
            or self.status,
            "pdf_url": (data.get("pdfUrl") or (data.get("pdf") or {}).get("url")
                        or self.pdf_url),
            "xml_url": data.get("xmlUrl") or self.xml_url,
            "number": data.get("number") or self.number,
            "validation_code": data.get("validationCode") or self.validation_code,
            "error_message": (data.get("statusDescription")
                               if data.get("status") == "ERROR" else False),
            "raw_response": str(data),
        })

    # ------------------------------------------------------------------
    # Webhook
    # ------------------------------------------------------------------
    @api.model
    def _process_webhook(self, payload):
        invoice_data = payload.get("invoice") or {}
        asaas_id = invoice_data.get("id")
        if not asaas_id:
            return False
        record = self.sudo().search([("asaas_id", "=", asaas_id)], limit=1)
        if not record:
            # NOTA QUE O ODOO NÃO PEDIU (22/09/2026).
            #
            # Antes: `_logger.info("não encontrada")` e fim. Mas nota que
            # não nasceu aqui é justamente a que importa — foi o Asaas
            # que emitiu sozinho, quase sempre por `invoiceSettings` de
            # assinatura. Com a Focus como emissor único, é a candidata a
            # DUPLICIDADE na prefeitura, e ela sumia num log.
            #
            # Agora vira espelho local (para ser vista e cancelada pela
            # tela) e atividade para o financeiro.
            record = self._gz_espelhar_nota_externa(invoice_data)
            if record:
                record._gz_alertar_nota_externa(invoice_data)
            return bool(record)
        record._apply_asaas_data(invoice_data)
        return True

    @api.model
    def _gz_espelhar_nota_externa(self, data):
        provedor = self.env["payment.transaction"]._asaas_provedor_do_webhook()
        if not provedor:
            _logger.warning(
                "Asaas: nota %s sem provider ativo para espelhar.",
                data.get("id"))
            return self.browse()
        Parceiro = self.env["res.partner"].sudo()
        parceiro = Parceiro._asaas_por_cliente(data.get("customer"))
        cobranca = self.env["payment.asaas.charge"].sudo().search(
            [("asaas_id", "=", data.get("payment"))], limit=1) \
            if data.get("payment") else self.env["payment.asaas.charge"]
        vals = {
            "provider_id": provedor.id,
            "asaas_id": data.get("id"),
            "partner_id": parceiro.id or False,
            "charge_id": cobranca.id or False,
            "service_description": data.get("serviceDescription"),
            "value": data.get("value") or 0.0,
            "effective_date": _asaas_to_date(data.get("effectiveDate")),
            "municipal_service_code": data.get("municipalServiceCode"),
            "municipal_service_name": data.get("municipalServiceName"),
        }
        status = self._gz_status_valido(data.get("status"))
        if status:
            vals["status"] = status
        nota = self.sudo().create(vals)
        nota._apply_asaas_data(data)
        return nota

    def _gz_alertar_nota_externa(self, data):
        """Atividade: NFS-e emitida pelo Asaas sem pedido do Odoo.

        Diz se a duplicidade está CONFIRMADA (a fatura da cobrança já tem
        NFS-e autorizada pela Focus) ou só possível. Nunca levanta: é
        alerta sobre um webhook, e derrubá-lo faria o Asaas reenviar.
        """
        self.ensure_one()
        try:
            fatura = self.charge_id.invoice_id or (
                self.charge_id.transaction_id.invoice_ids[:1]
                if self.charge_id.transaction_id else False)
            # `l10n_br_fiscal_state` é do gz_emissao_notas_focus, que
            # este módulo não declara: checagem por existência é defesa
            # legítima contra módulo opcional, não nome suposto.
            focus = (fatura and "l10n_br_fiscal_state" in fatura._fields
                     and fatura.l10n_br_fiscal_state)
            if focus in ("authorized", "pending"):
                gravidade = _("DUPLICIDADE CONFIRMADA: a fatura %(f)s já "
                              "tem NFS-e %(s)s pela Focus.") % {
                    "f": fatura.name, "s": focus}
            else:
                gravidade = _("Possível duplicidade: confira se a mesma "
                              "prestação foi ou será emitida pela Focus.")
            liberado = self._gz_emissao_liberada()
            corpo = _(
                "NFS-E EMITIDA PELO ASAAS, NÃO PELO ODOO.\n\n"
                "%(grav)s\n\n"
                "Nota Asaas: %(id)s — situação %(st)s — número %(num)s\n"
                "Valor: %(val)s — cliente: %(cli)s\n"
                "Cobrança: %(cob)s\n\n"
                "%(acao)s") % {
                "grav": gravidade, "id": self.asaas_id,
                "st": data.get("status") or "?",
                "num": data.get("number") or "—",
                "val": data.get("value"),
                "cli": self.partner_id.display_name or data.get("customer"),
                "cob": data.get("payment") or "avulsa",
                "acao": _(
                    "A emissão pelo Asaas está LIBERADA por parâmetro — "
                    "confirme que é intencional.") if liberado else _(
                    "A Focus é o emissor único. Se a nota ainda está "
                    "agendada, cancele-a no Asaas (Notas Fiscais Asaas → "
                    "Cancelar) antes da emissão. Se já foi autorizada, "
                    "cancele a duplicata na prefeitura e desative a "
                    "emissão automática da assinatura."),
            }
            documento = fatura or self.partner_id \
                or self.env.company.partner_id
            responsavel = self.env[
                "payment.transaction"]._asaas_responsavel_financeiro()
            with self.env.cr.savepoint():
                documento.sudo().activity_schedule(
                    "mail.mail_activity_data_todo",
                    summary=_("NFS-e emitida pelo Asaas — verificar "
                              "duplicidade"),
                    note=corpo, user_id=responsavel.id)
        except Exception:  # noqa: BLE001
            _logger.exception(
                "Asaas: falha ao alertar nota externa %s", self.asaas_id)
