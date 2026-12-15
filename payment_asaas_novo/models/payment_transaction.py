# -*- coding: utf-8 -*-
import logging
from datetime import timedelta
from urllib.parse import urlencode

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import const
from .asaas_cliente_conta import cliente_invalido
from .payment_asaas_charge import _asaas_to_date

_logger = logging.getLogger(__name__)


# Namespace do advisory lock. O polling do navegador e o webhook chegam
# pela mesma transacao e ambos chamam _post_process(); sem serializacao um
# espera o lock de linha do outro no Postgres, SEM timeout. Com dois
# workers, dois pedidos presos congelam o Odoo inteiro — backend incluido.
ASAAS_LOCK_NS = 8412734


class ConcurrentUpdateError(Exception):
    """Outro processo esta mexendo na mesma transacao agora."""

# Intervalo minimo entre consultas a API pelo mesmo tx no fluxo interativo.
ASAAS_POLL_THROTTLE_S = 15

# Timeout curto no caminho interativo. O default de 30s do cliente e
# aceitavel em cron; num request que segura worker, nao e.
ASAAS_POLL_TIMEOUT_S = 8


ASAAS_STATUS_MAPPING = {
    "PENDING": "pending",
    "AWAITING_RISK_ANALYSIS": "pending",
    "APPROVED_BY_RISK_ANALYSIS": "pending",
    "AUTHORIZED": "authorized",
    "CONFIRMED": "done",
    "RECEIVED": "done",
    "RECEIVED_IN_CASH": "done",
    "REFUND_REQUESTED": "done",
    "REFUNDED": "cancel",
    "CHARGEBACK_REQUESTED": "error",
    "CHARGEBACK_DISPUTE": "error",
    "OVERDUE": "error",
    "DELETED": "cancel",
}


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    asaas_payment_id = fields.Char(string="ID Cobrança Asaas", index=True, copy=False)
    asaas_installment_id = fields.Char(string="ID Parcelamento Asaas", index=True, copy=False)
    asaas_invoice_url = fields.Char(string="URL Fatura Asaas", readonly=True)
    asaas_bank_slip_url = fields.Char(string="URL Boleto", readonly=True)
    asaas_boleto_identification_field = fields.Char(string="Linha Digitável", readonly=True)
    asaas_due_date = fields.Date(string="Vencimento Asaas", readonly=True)
    asaas_pix_qrcode = fields.Text(string="PIX Copia e Cola", readonly=True)
    asaas_pix_qrcode_image = fields.Binary(string="QR Code PIX", readonly=True, attachment=False)
    asaas_status = fields.Char(string="Status Asaas", readonly=True)
    asaas_last_poll = fields.Datetime(
        string="Ultima consulta Asaas", readonly=True, copy=False,
        help="Usado para limitar a frequencia de consultas a API no polling "
             "do checkout.")

    # ------------------------------------------------------------------
    # Specific provider hook
    # ------------------------------------------------------------------
    def _get_specific_rendering_values(self, processing_values):
        res = super()._get_specific_rendering_values(processing_values)
        if self.provider_code != "asaas_novo":
            return res
        # Card, PIX e boleto usam fluxo direct via controllers dedicados.
        method_code = ""
        if self.payment_method_id:
            method_code = (
                self.payment_method_id.primary_payment_method_id.code
                or self.payment_method_id.code
                or ""
            )
        if method_code in ("card", "pix", "boleto"):
            return {
                "api_url": "",
                "url_params": {},
                "reference": self.reference,
            }
        # Outros fluxos: criar pagamento e redirecionar para a fatura Asaas.
        if not self.asaas_payment_id:
            self._asaas_create_payment()
        return {
            "api_url": self.asaas_invoice_url or "",
            "url_params": {},
            "reference": self.reference,
        }

    def _send_payment_request(self):
        # Compatibilidade com fluxos S2S (não usado — Asaas é redirect/hosted invoice)
        super()._send_payment_request()
        if self.provider_code == "asaas_novo" and not self.asaas_payment_id:
            self._asaas_create_payment()

    def _send_refund_request(self):
        if self.provider_code != "asaas_novo":
            return super()._send_refund_request()

        self.ensure_one()
        source_tx = self.source_transaction_id
        if not source_tx:
            raise ValidationError(_("Transação original não encontrada para o estorno Asaas."))
        if not source_tx.asaas_payment_id:
            raise ValidationError(_("A transação original não possui cobrança Asaas vinculada."))

        refund_amount = abs(self.amount)
        source_amount = abs(source_tx.amount)
        is_full_refund = abs(refund_amount - source_amount) < 0.00001

        client = self.provider_id._get_asaas_client()

        # Descobre a forma de pagamento pelo espelho local — o fluxo de
        # estorno da Asaas é COMPLETAMENTE diferente pra boleto pago
        # (não devolve na hora, exige preenchimento de dados bancários
        # pelo cliente) do que pra cartão/PIX (devolve direto).
        mirror = self.env["payment.asaas.charge"].sudo().search(
            [("asaas_id", "=", source_tx.asaas_payment_id)], limit=1
        )
        if mirror and mirror.billing_type == "BOLETO":
            data = client.refund_bank_slip(source_tx.asaas_payment_id)
            request_url = (data or {}).get("requestUrl")
            mirror.write({"bank_slip_refund_request_url": request_url})
            self.provider_reference = source_tx.asaas_payment_id
            # Não marca como concluído — o estorno de boleto só termina
            # depois que o CLIENTE preenche o link. Fica pendente até
            # o webhook/sincronização confirmar.
            self._set_pending()
            if request_url:
                source_tx.message_post(body=_(
                    "Estorno de boleto solicitado. Link para o cliente "
                    "preencher os dados bancários: %s"
                ) % request_url)
            return

        if source_tx.asaas_installment_id and is_full_refund:
            data = client.refund_installment(source_tx.asaas_installment_id)
        else:
            refund_value = None if is_full_refund else refund_amount
            data = client.refund_payment(source_tx.asaas_payment_id, value=refund_value)

        self.provider_reference = (data or {}).get("id") or source_tx.asaas_payment_id
        self._set_done()

        if data:
            source_tx._asaas_store_payment_data(data)
            source_tx._asaas_apply_status(data.get("status") or source_tx.asaas_status or "")

    def _asaas_store_payment_data(self, data, billing_type=None):
        self.ensure_one()
        invoice_url = data.get("invoiceUrl")
        instant_billing = billing_type == "CREDIT_CARD"
        if invoice_url and "autoRedirect=" not in invoice_url:
            separator = "&" if "?" in invoice_url else "?"
            invoice_url = f"{invoice_url}{separator}autoRedirect={'true' if instant_billing else 'false'}"

        self.write({
            "asaas_payment_id": data.get("id"),
            "asaas_installment_id": data.get("installment"),
            "asaas_invoice_url": invoice_url,
            "asaas_bank_slip_url": data.get("bankSlipUrl"),
            "asaas_due_date": _asaas_to_date(data.get("dueDate")),
            "asaas_status": data.get("status"),
            "provider_reference": data.get("id"),
        })

        self.env["payment.asaas.charge"].sudo()._sync_from_asaas(self.provider_id, data)

    def _asaas_enviar_cobranca(self, payload):
        """Envia a cobrança; se o Asaas recusar o CLIENTE, refaz e tenta UMA
        vez de novo (29/09/2026). Seguro também no cartão: a recusa vem antes
        de qualquer débito."""
        self.ensure_one()
        cliente = self.provider_id._get_asaas_client()
        try:
            return cliente.create_payment(payload)
        except UserError as erro:
            if not cliente_invalido(erro):
                raise
            _logger.warning("Asaas: cliente %s recusado na conta de %s; refazendo.",
                            payload.get("customer"), self.provider_id.display_name)
            parceiro = self.partner_id
            parceiro._asaas_esquecer_cliente(self.provider_id)
            novo = dict(payload, customer=parceiro._asaas_get_or_create_customer(
                self.provider_id, ignorar_legado=True))
            return cliente.create_payment(novo)

    def _asaas_prepare_direct_card_payload(self, card_data, remote_ip):
        self.ensure_one()
        provider = self.provider_id
        partner = self.partner_id
        if not partner:
            raise ValidationError(_("Transação sem cliente."))

        asaas_customer_id = partner._asaas_get_or_create_customer(provider)
        installments = int(card_data.get("installments") or 1)
        # Repasse das taxas (29/09/2026): ANTES do payload, para o valor
        # enviado já ser o total com a linha de juros no pedido.
        self._asaas_aplicar_juros_parcelamento(installments)
        # `context_today` e nao `date.today()`: o segundo usa a data do
        # SERVIDOR, que roda em UTC. Depois das 21h em Brasilia ja e o dia
        # seguinte la, e o vencimento do boleto saia um dia a frente do
        # combinado — errado por um dia, todo dia, sem sintoma nenhum.
        due_date = (fields.Date.context_today(self)
                    + timedelta(days=3)).isoformat()

        payload = {
            "customer": asaas_customer_id,
            "billingType": "CREDIT_CARD",
            "value": float(self.amount),
            "dueDate": due_date,
            "description": self.reference,
            "externalReference": self.reference,
            "creditCard": {
                "holderName": card_data.get("holder_name"),
                "number": card_data.get("card_number"),
                "expiryMonth": card_data.get("expiry_month"),
                "expiryYear": card_data.get("expiry_year"),
                "ccv": card_data.get("ccv"),
            },
            "creditCardHolderInfo": {
                "name": card_data.get("holder_name"),
                "email": card_data.get("email") or self.partner_email or partner.email,
                "cpfCnpj": card_data.get("cpf_cnpj"),
                "postalCode": card_data.get("postal_code"),
                "addressNumber": card_data.get("address_number") or "S/N",
                "phone": card_data.get("phone") or self.partner_phone or partner.phone,
            },
            "remoteIp": remote_ip,
        }
        self._asaas_aplicar_parcelamento(payload, installments)
        return payload

    def _asaas_aplicar_parcelamento(self, payload, installments):
        """Parcelamento pelo `totalValue` — o Asaas divide e acerta o centavo.

        **Por que não `installmentValue`.** A versão anterior mandava
        `round(amount / n, 2)` por parcela. R$ 100 em 3x virava 3 x 33,33
        = R$ 99,99 (um centavo aberto no título para sempre); R$ 200 em
        3x virava 3 x 66,67 = R$ 200,01 (paciente cobrado a mais). Errado
        por um centavo, sem erro nenhum — o tipo de divergência que só
        aparece na conciliação, e nunca se sabe de onde veio.

        Com `totalValue` o Asaas calcula as parcelas e joga a diferença
        de arredondamento na última (docs.asaas.com, "Criar nova
        cobrança", conferido em 22/09/2026).

        **Por que tirar `value`.** A regra documentada é
        `installmentCount` com UM entre `installmentValue` e
        `totalValue`; `value` é só para cobrança avulsa. O caminho de
        cartão direto mandava `value` + `installmentCount`, fora do
        formato — o resultado dependia de como a API interpretasse.

        Uma parcela só: `value` e nenhum atributo de parcelamento, que é
        o que a documentação exige para cobrança avulsa.
        """
        if installments > 1:
            payload.pop("value", None)
            payload.pop("installmentValue", None)
            payload["installmentCount"] = installments
            payload["totalValue"] = float(self.amount)
        else:
            payload["value"] = float(self.amount)
        return payload

    # ------------------------------------------------------------------
    # Create payment in Asaas
    # ------------------------------------------------------------------
    def _asaas_create_payment(self):
        self.ensure_one()
        provider = self.provider_id
        partner = self.partner_id
        if not partner:
            raise ValidationError(_("Transação sem cliente."))

        asaas_customer_id = partner._asaas_get_or_create_customer(provider)
        selected_method_code = None
        if self.payment_method_id:
            selected_method_code = (
                self.payment_method_id.primary_payment_method_id.code
                or self.payment_method_id.code
            )
        billing_type = const.PAYMENT_METHODS_MAPPING.get(
            selected_method_code,
            provider.asaas_default_billing_type or "UNDEFINED",
        )
        installments = int(self.env.context.get("asaas_installments") or 1)
        # `context_today` e nao `date.today()`: o segundo usa a data do
        # SERVIDOR, que roda em UTC. Depois das 21h em Brasilia ja e o dia
        # seguinte la, e o vencimento do boleto saia um dia a frente do
        # combinado — errado por um dia, todo dia, sem sintoma nenhum.
        due_date = (fields.Date.context_today(self)
                    + timedelta(days=3)).isoformat()
        success_url = "%s/payment/asaas/return?%s" % (
            provider.get_base_url(),
            urlencode({"reference": self.reference}),
        )

        payload = {
            "customer": asaas_customer_id,
            "billingType": billing_type,
            "dueDate": due_date,
            "description": self.reference,
            "externalReference": self.reference,
        }
        if billing_type == "CREDIT_CARD" and success_url.startswith("https://"):
            payload["callback"] = {
                "successUrl": success_url,
                "autoRedirect": True,
            }
        # Parcelar só onde o Asaas parcela pela escolha do cliente
        # (cartão, ou UNDEFINED que abre o checkout). Boleto e PIX
        # parcelados seriam carnê — outro produto, não pedido aqui.
        self._asaas_aplicar_parcelamento(
            payload,
            installments if billing_type in ("CREDIT_CARD", "UNDEFINED")
            else 1)

        client = provider._get_asaas_client()
        data = self._asaas_enviar_cobranca(payload)
        self._asaas_store_payment_data(data, billing_type=billing_type)

        # Carrega QR Code se PIX
        if billing_type == "PIX" and data.get("id"):
            try:
                qr = client.get_pix_qrcode(data["id"])
                self.write({
                    "asaas_pix_qrcode": qr.get("payload"),
                    "asaas_pix_qrcode_image": qr.get("encodedImage"),
                })
            except Exception:
                _logger.exception("Falha ao recuperar QR Code PIX")
        elif billing_type == "BOLETO" and data.get("id"):
            self._asaas_sync_boleto_data(client=client)
        return data

    def _asaas_sync_boleto_data(self, client=None):
        self.ensure_one()
        if not self.asaas_payment_id:
            return False

        client = client or self.provider_id._get_asaas_client()
        values = {}
        try:
            identification = client.get_boleto_identification_field(self.asaas_payment_id)
            values["asaas_boleto_identification_field"] = (
                identification.get("identificationField")
                or identification.get("value")
                or identification.get("linhaDigitavel")
                or False
            )
        except Exception:
            _logger.exception("Falha ao recuperar linha digitavel do boleto")

        try:
            payment_data = client.get_payment(self.asaas_payment_id)
            values.update({
                "asaas_bank_slip_url": payment_data.get("bankSlipUrl") or self.asaas_bank_slip_url,
                "asaas_due_date": _asaas_to_date(payment_data.get("dueDate")) or self.asaas_due_date,
            })
        except Exception:
            _logger.exception("Falha ao sincronizar dados do boleto")

        if values:
            self.write(values)
        return True

    # ------------------------------------------------------------------
    # Status update from webhook / polling
    # ------------------------------------------------------------------
    def _asaas_finalize_linked_payment(self):
        """Posta o account.payment vinculado, e ACUSA quando não consegue.

        **A divergência de caixa silenciosa que isto corrige.**

        A versão anterior engolia a exceção com um `_logger.exception` e
        seguia. A sequência que isso permitia: o Asaas confirma o
        pagamento, a transação vira `done`, o `account.payment` falha ao
        postar, e ninguém é avisado. O título continua em aberto no Odoo
        com o dinheiro já na conta.

        Ninguém percebe até a conciliação bancária, semanas depois — e
        aí o trabalho é reconstituir o que aconteceu.

        **Log não é aviso.** `_logger.exception` num webhook que roda de
        madrugada é o mesmo que silêncio. A falha precisa aparecer onde
        alguém olha: uma atividade no documento, para o financeiro.

        O `except` continua amplo de propósito — derrubar o webhook faria
        o Asaas reenviar e o problema virar dois. O que muda é o que
        acontece depois dele.
        """
        self.ensure_one()
        if "payment_id" not in self._fields or not self.payment_id:
            return

        payment = self.payment_id
        # SAVEPOINT (22/09/2026). O `except` amplo sem ele tinha dois
        # defeitos, ambos silenciosos:
        #
        # * erro de BANCO (constraint, sequência) deixa a transação
        #   abortada. A atividade de alerta falhava junto, o `done` da
        #   transação se perdia no commit — o alerta que existe para não
        #   ser silencioso ficava silencioso;
        # * `UserError` no MEIO do `action_post` não desfaz o que já foi
        #   gravado antes do `raise`. Engolida a exceção, o webhook
        #   commitava um pagamento meio-postado.
        #
        # Com o savepoint, a falha desfaz só a tentativa de postar; o
        # resto da transação segue sã e o alerta consegue ser gravado.
        try:
            with self.env.cr.savepoint():
                if payment.state == "draft":
                    payment.action_post()
                if payment.state == "in_process":
                    payment.action_validate()
        except Exception as exc:  # noqa: BLE001 — não pode derrubar o webhook
            self.env.invalidate_all()
            _logger.exception(
                "Falha ao finalizar account.payment %s para tx %s",
                payment.id,
                self.reference,
            )
            self._asaas_alertar_divergencia(payment, exc)

    def _asaas_alertar_divergencia(self, payment, exc):
        """Cria atividade para o financeiro sobre pagamento não registrado.

        Nunca levanta: o alerta é sobre uma falha, e falhar ao alertar
        não pode virar uma segunda falha que derruba o webhook. Se nem a
        atividade sair, resta o log — mas aí já são duas coisas quebradas,
        e a primeira está registrada.

        A atividade nasce no documento mais específico disponível: a
        fatura, se houver, senão o próprio pagamento. É onde quem
        conferir a conta vai olhar.
        """
        self.ensure_one()
        try:
            documento = self._asaas_documento_para_alerta(payment)
            if not documento:
                return
            corpo = _(
                "PAGAMENTO CONFIRMADO NO ASAAS E NÃO REGISTRADO NO ODOO.\n\n"
                "Transação: %(ref)s\n"
                "Cobrança Asaas: %(asaas)s\n"
                "Valor: %(valor)s\n"
                "account.payment: %(pay)s (estado: %(estado)s)\n"
                "Erro: %(erro)s\n\n"
                "O dinheiro entrou na conta Asaas. Enquanto este "
                "lançamento não for postado, o título fica em aberto no "
                "Odoo e a diferença só aparece na conciliação bancária."
            ) % {
                "ref": self.reference or "",
                "asaas": getattr(self, "asaas_payment_id", "") or "",
                "valor": self.amount,
                "pay": payment.name or payment.id,
                "estado": payment.state,
                "erro": str(exc)[:300],
            }
            # Savepoint pelo mesmo motivo do de cima: falha de banco ao
            # criar a atividade não pode abortar a transação do webhook.
            with self.env.cr.savepoint():
                documento.activity_schedule(
                    "mail.mail_activity_data_todo",
                    summary=_("Asaas: pagamento recebido e não registrado"),
                    note=corpo,
                    user_id=self._asaas_responsavel_financeiro().id,
                )
        except Exception:  # noqa: BLE001
            _logger.exception(
                "Asaas: falha ao criar a atividade de divergência da tx %s",
                self.reference)

    def _asaas_documento_para_alerta(self, payment):
        """Fatura vinculada, ou o pagamento. O que tiver chatter."""
        self.ensure_one()
        faturas = getattr(self, "invoice_ids", False)
        if faturas:
            return faturas[0]
        if payment and hasattr(payment, "activity_schedule"):
            return payment
        return None

    def _asaas_responsavel_financeiro(self):
        """Quem recebe a atividade.

        Preferência: quem tem o grupo de faturamento; senão, o admin.
        Atividade sem responsável fica órfã e ninguém a vê — o que
        recriaria o silêncio que este mecanismo existe para quebrar.
        """
        grupo = self.env.ref("account.group_account_invoice",
                             raise_if_not_found=False)
        if grupo:
            usuario = self.env["res.users"].sudo().search(
                [("group_ids", "in", grupo.ids), ("active", "=", True)],
                limit=1)
            if usuario:
                return usuario
        return self.env.ref("base.user_admin", raise_if_not_found=False) \
            or self.env.user

    def _asaas_try_lock(self):
        """Tenta tomar o lock desta transacao sem bloquear.

        Devolve False se outro processo ja esta mexendo nela. Quem nao
        pegou o lock DESISTE em vez de esperar: o webhook sera reenviado
        pelo Asaas e o polling tenta de novo em segundos. Esperar seria
        segurar um worker por tempo indefinido.
        """
        self.ensure_one()
        self.env.cr.execute(
            "SELECT pg_try_advisory_xact_lock(%s, %s)",
            (ASAAS_LOCK_NS, self.id),
        )
        return bool(self.env.cr.fetchone()[0])

    def _asaas_apply_status(self, asaas_status):
        self.ensure_one()
        normalized_status = (asaas_status or "").strip().upper()
        target = ASAAS_STATUS_MAPPING.get(normalized_status, "pending")
        novo_status = normalized_status or asaas_status
        # Gravar so quando muda. Antes, cada poll do checkout fazia um
        # UPDATE e prendia a linha por toda a requisicao.
        if novo_status and novo_status != self.asaas_status:
            self.asaas_status = novo_status
        # Estado ja alcancado: nada a fazer. Evita repetir o trabalho a
        # cada 3 segundos enquanto o modal do PIX estiver aberto.
        # `done` e a excecao: a transacao pode estar concluida com o
        # account.payment ainda por postar, e essa finalizacao precisa
        # de nova tentativa (ela ja e barata e idempotente por dentro).
        if target == self.state and target != "done":
            return
        if target == "pending":
            self._set_pending()
        elif target == "authorized":
            self._set_authorized()
        elif target == "done":
            self._set_done()
            if hasattr(self, "is_post_processed") and not self.is_post_processed:
                self._post_process()
            self._asaas_finalize_linked_payment()
        elif target == "cancel":
            self._set_canceled(state_message=_("Cobrança Asaas estornada/excluída."))
        elif target == "error":
            self._set_error(_("Cobrança Asaas em estado de erro: %s") % normalized_status)

    @api.model
    def _search_by_reference(self, provider_code, payment_data):
        if provider_code != 'asaas_novo':
            return super()._search_by_reference(provider_code, payment_data)

        reference = payment_data.get('reference') or payment_data.get('externalReference')
        if not reference:
            return self
        return self.search([
            ('reference', '=', reference),
            ('provider_code', '=', 'asaas_novo'),
        ], limit=1)

    @api.model
    def _asaas_provedor_do_webhook(self):
        """O provider que o controlador AUTENTICOU pelo token.

        Vem no contexto (`asaas_provider_id`). Buscar "o primeiro
        provider Asaas ativo" acertaria hoje, com um só, e erraria em
        silêncio no dia em que houver dois — o espelho seria gravado no
        provider errado. A busca fica só como reserva para chamadas que
        não passam pelo controlador (testes, shell).
        """
        pid = self.env.context.get("asaas_provider_id")
        Provider = self.env["payment.provider"].sudo()
        if pid:
            return Provider.browse(pid).exists()
        return Provider.search([
            ("code", "=", "asaas_novo"),
            ("state", "in", ("enabled", "test")),
        ], limit=1)

    @api.model
    def _asaas_process_webhook(self, payload):
        event = payload.get("event") or ""
        if event.startswith("SUBSCRIPTION_"):
            return self._asaas_process_subscription_webhook(payload)
        if event.startswith("INVOICE_"):
            return self.env["payment.asaas.invoice"].sudo()._process_webhook(payload)

        payment = payload.get("payment") or {}
        ext_ref = payment.get("externalReference")
        asaas_id = payment.get("id")
        tx = self.search([("asaas_payment_id", "=", asaas_id)], limit=1)
        if not tx and ext_ref:
            # `provider_code` no domínio: `reference` é a referência da
            # TRANSAÇÃO do Odoo (S00042-1) e não é exclusiva do Asaas.
            # Sem o filtro, um gatilho do Asaas alcançava transação de
            # outro provedor e mudava o estado dela.
            tx = self.search([
                ("reference", "=", ext_ref),
                ("provider_code", "=", "asaas_novo"),
            ], limit=1)
        if not tx:
            _logger.info("Asaas webhook ignorado (tx não encontrada): %s %s", event, asaas_id)
            # Mesmo sem transação Odoo (ex: cobrança gerada por assinatura
            # sem tx associada), atualiza o espelho local se existir.
            #
            # PELO PAYLOAD, NÃO PELA API (22/09/2026 — o 408 do v3).
            #
            # Aqui havia `_sync_from_asaas_by_id`, que faz GET na API do
            # Asaas DE DENTRO do webhook — para buscar exatamente o
            # objeto que acabou de chegar em `payload["payment"]`. Com a
            # API lenta, o handler estourava o prazo do Asaas, que
            # registrava 408, reenviava, e penalizava a fila. É o caso das
            # cobranças de ASSINATURA, que não têm transação no Odoo — as
            # que mais geram eventos.
            #
            # O ramo com transação (abaixo) sempre usou o payload. Os dois
            # passam a fazer igual.
            if asaas_id:
                provedor = self._asaas_provedor_do_webhook()
                if provedor:
                    self.env["payment.asaas.charge"].sudo()._sync_from_asaas(
                        provedor, payment)
            return False
        # Mesmo lock usado pelo polling do checkout. Se o navegador do
        # cliente estiver processando esta transacao neste instante, o
        # webhook devolve erro e o Asaas reenvia em segundos — melhor do
        # que os dois disputarem o lock de linha e travarem um worker cada.
        if not tx._asaas_try_lock():
            _logger.info(
                "Asaas webhook: tx %s ocupada, deixando para o reenvio",
                tx.reference)
            raise ConcurrentUpdateError(
                "Transacao %s em processamento concorrente" % tx.reference)
        tx._asaas_apply_status(payment.get("status") or "")
        # Atualiza o espelho
        self.env["payment.asaas.charge"].sudo()._sync_from_asaas(tx.provider_id, payment)
        return True

    @api.model
    def _asaas_process_subscription_webhook(self, payload):
        subscription_data = payload.get("subscription") or {}
        asaas_id = subscription_data.get("id")
        if not asaas_id:
            return False
        record = self.env["payment.asaas.subscription"].sudo().search(
            [("asaas_id", "=", asaas_id)], limit=1
        )
        if not record:
            _logger.info("Asaas webhook: assinatura %s não encontrada localmente", asaas_id)
            return False
        record.write({
            "status": subscription_data.get("status") or record.status,
            "raw_response": str(subscription_data),
        })
        return True

    # ------------------------------------------------------------------
    # Cron polling (fallback caso webhook falhe)
    # ------------------------------------------------------------------
    @api.model
    def _cron_asaas_poll_pending(self):
        pending = self.search([
            ("provider_code", "=", "asaas_novo"),
            ("state", "in", ["draft", "pending", "authorized"]),
            ("asaas_payment_id", "!=", False),
        ], limit=200)
        for tx in pending:
            # MESMO LOCK do webhook e do checkout (22/09/2026). Sem ele o
            # cron processava a transação ao mesmo tempo que o webhook do
            # mesmo pagamento — dois `_set_done`, duas tentativas de
            # postar. Ocupada: pula; o próximo ciclo (15 min) ou o
            # próprio webhook resolve.
            if not tx._asaas_try_lock():
                continue
            try:
                # SAVEPOINT POR TRANSAÇÃO: erro de banco numa delas
                # abortava o cursor e as demais 199 falhavam em cascata,
                # todas com a mesma mensagem enganosa no log.
                with self.env.cr.savepoint():
                    client = tx.provider_id._get_asaas_client()
                    data = client.get_payment(tx.asaas_payment_id)
                    tx._asaas_apply_status(data.get("status") or "")
            except Exception:  # noqa: BLE001 — uma tx não derruba o lote
                self.env.invalidate_all()
                _logger.exception("Asaas polling falhou para tx %s", tx.id)
