# -*- coding: utf-8 -*-
"""
Cliente HTTP centralizado para a API Asaas v3.
Documentação: https://docs.asaas.com/reference
"""
import json
import logging
import requests

from odoo import _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

API_TIMEOUT = 30
USER_AGENT = "Odoo19-Asaas-Integration/1.0"


class AsaasClient:
    """Wrapper minimalista da API Asaas. Instanciado a partir de payment.provider."""

    def __init__(self, api_key, environment="sandbox"):
        if not api_key:
            raise UserError(_("Chave de API Asaas não configurada."))
        self.api_key = api_key
        self.environment = environment
        if environment == "production":
            self.base_url = "https://api.asaas.com/v3"
        else:
            self.base_url = "https://api-sandbox.asaas.com/v3"

    # ------------------------------------------------------------------
    # Core HTTP
    # ------------------------------------------------------------------
    def _headers(self):
        return {
            "access_token": self.api_key,
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        }

    def _request(self, method, path, params=None, payload=None, timeout=None):
        url = f"{self.base_url}{path}"
        try:
            resp = requests.request(
                method=method,
                url=url,
                headers=self._headers(),
                params=params,
                data=json.dumps(payload) if payload is not None else None,
                timeout=timeout or API_TIMEOUT,
            )
        except requests.exceptions.RequestException as exc:
            _logger.exception("Asaas: erro de rede em %s %s", method, url)
            raise UserError(_("Erro de comunicação com Asaas: %s") % exc)

        try:
            data = resp.json()
        except ValueError:
            data = {"raw": resp.text}

        if resp.status_code >= 400:
            errors = data.get("errors") if isinstance(data, dict) else None
            msg = errors[0].get("description") if errors else resp.text
            _logger.error(
                "Asaas API erro [%s] %s %s -> Payload: %s -> Response: %s",
                resp.status_code,
                method,
                url,
                json.dumps(payload) if payload else "None",
                json.dumps(data),
            )
            raise UserError(_("Asaas (%s): %s") % (resp.status_code, msg))
        return data

    # ------------------------------------------------------------------
    # Extrato e saldo
    # ------------------------------------------------------------------
    def get_balance(self):
        """Saldo atual da conta Asaas."""
        return self._request("GET", "/finance/balance")

    def list_financial_transactions(self, start_date=None, finish_date=None,
                                    offset=0, limit=100, order="asc"):
        """Extrato: movimentações que impactaram o saldo no período.

        **GET sem body.** A documentação avisa em destaque que uma
        requisição GET com body preenchido devolve 403 — e o `_request`
        acima só envia body quando `payload` é informado, então basta
        NÃO passar payload aqui. Deixar explícito porque é o tipo de
        detalhe que custa uma tarde de depuração.

        Limite máximo de 100 por página. O retorno traz `hasMore` e
        `totalCount`, que é o que permite paginar sem adivinhar.
        """
        params = {"offset": offset, "limit": min(int(limit or 100), 100),
                  "order": order}
        if start_date:
            params["startDate"] = str(start_date)
        if finish_date:
            params["finishDate"] = str(finish_date)
        return self._request("GET", "/financialTransactions", params=params)

    # ------------------------------------------------------------------
    # Split de pagamento
    # ------------------------------------------------------------------
    # O split é funcionalidade EXCLUSIVA da API: não existe pela
    # interface web do Asaas. Sem estes métodos, não há split nenhum.
    def get_wallet_id(self):
        """walletId da própria conta (ou da subconta desta chave)."""
        return self._request("GET", "/wallets")

    def list_payment_splits(self, payment_id):
        """Splits configurados numa cobrança."""
        return self._request("GET", f"/payments/{payment_id}/splits")

    def get_split(self, split_id):
        return self._request("GET", f"/payments/splits/{split_id}")

    def list_splits(self, params=None):
        """Splits da conta, com os filtros aceitos pela API."""
        return self._request("GET", "/payments/splits", params=params or {})

    # ------------------------------------------------------------------
    # Transferências
    # ------------------------------------------------------------------
    def list_transfers(self, params=None):
        return self._request("GET", "/transfers", params=params or {})

    def get_transfer(self, transfer_id):
        return self._request("GET", f"/transfers/{transfer_id}")

    # ------------------------------------------------------------------
    # Customers
    # ------------------------------------------------------------------
    def create_customer(self, payload):
        return self._request("POST", "/customers", payload=payload)

    def update_customer(self, customer_id, payload):
        return self._request("POST", f"/customers/{customer_id}", payload=payload)

    def get_customer(self, customer_id):
        return self._request("GET", f"/customers/{customer_id}")

    def find_customer_by_cpfcnpj(self, cpf_cnpj):
        data = self._request("GET", "/customers", params={"cpfCnpj": cpf_cnpj})
        items = data.get("data") or []
        return items[0] if items else None

    # ------------------------------------------------------------------
    # Payments / Charges
    # ------------------------------------------------------------------
    def create_payment(self, payload):
        """Cria cobrança avulsa ou parcelada.
        billingType: BOLETO | PIX | CREDIT_CARD | UNDEFINED
        Para parcelamento envie: installmentCount + installmentValue (ou totalValue).
        """
        return self._request("POST", "/payments", payload=payload)

    def get_payment(self, payment_id, timeout=None):
        return self._request("GET", f"/payments/{payment_id}", timeout=timeout)

    def update_payment(self, payment_id, payload):
        """Atualiza uma cobrança existente (valor, vencimento, descrição
        etc.) — só funciona pra cobranças ainda não pagas."""
        return self._request("PUT", f"/payments/{payment_id}", payload=payload)

    def delete_payment(self, payment_id):
        return self._request("DELETE", f"/payments/{payment_id}")

    def refund_payment(self, payment_id, value=None, description=None):
        """Estorno total (sem value) ou parcial (com value). Só vale
        pra cobrança de CARTÃO (recebida/confirmada) ou PIX (integral
        ou vários parciais, soma não pode passar do valor recebido).
        NÃO usar para BOLETO PAGO — a Asaas exige um fluxo totalmente
        diferente nesse caso (veja refund_bank_slip)."""
        payload = {}
        if value is not None:
            payload["value"] = value
        if description:
            payload["description"] = description
        return self._request("POST", f"/payments/{payment_id}/refund", payload=payload or None)

    def refund_bank_slip(self, payment_id):
        """Estorno de BOLETO JÁ PAGO — fluxo completamente diferente do
        estorno de cartão/PIX. Não devolve o dinheiro na hora: retorna
        um link (`requestUrl`) que precisa ser mandado pro cliente
        pagador preencher dados bancários e enviar documento, pra só
        DEPOIS a Asaas processar a devolução de fato. Não use isto para
        cobrança de cartão/PIX, nem para boleto ainda não pago."""
        return self._request("POST", f"/payments/{payment_id}/bankSlip/refund")

    def list_refunds(self, payment_id):
        """Lista os estornos já solicitados/processados para esta
        cobrança, com status: PENDING, DONE ou CANCELLED."""
        return self._request("GET", f"/payments/{payment_id}/refunds")

    def get_pix_qrcode(self, payment_id):
        """Retorna { encodedImage, payload, expirationDate } para cobranças PIX."""
        return self._request("GET", f"/payments/{payment_id}/pixQrCode")

    def get_boleto_identification_field(self, payment_id):
        return self._request("GET", f"/payments/{payment_id}/identificationField")

    # ------------------------------------------------------------------
    # Installments
    # ------------------------------------------------------------------
    def get_installment(self, installment_id):
        return self._request("GET", f"/installments/{installment_id}")

    def refund_installment(self, installment_id, value=None):
        """Estorno de parcelamento — só CARTÃO (recebido/confirmado).
        `value`: se omitido, estorna o valor total do parcelamento."""
        payload = {"value": value} if value is not None else None
        return self._request(
            "POST", f"/installments/{installment_id}/refund", payload=payload
        )

    # ------------------------------------------------------------------
    # Subscriptions (assinaturas / recorrência)
    # ------------------------------------------------------------------
    def create_subscription(self, payload):
        """Cria assinatura recorrente.
        cycle: WEEKLY | BIWEEKLY | MONTHLY | QUARTERLY | SEMIANNUALLY | YEARLY
        billingType: BOLETO | PIX | CREDIT_CARD | UNDEFINED

        Se o payload incluir creditCard/creditCardHolderInfo (captura
        direta de cartão), a Asaas recomenda timeout mínimo de 60s pra
        evitar timeout + duplicidade na captura — por isso o timeout
        aqui é maior que o padrão do cliente.
        """
        timeout = 60 if "creditCard" in payload else None
        return self._request("POST", "/subscriptions", payload=payload, timeout=timeout)

    def get_subscription(self, subscription_id):
        return self._request("GET", f"/subscriptions/{subscription_id}")

    def update_subscription(self, subscription_id, payload):
        return self._request("POST", f"/subscriptions/{subscription_id}", payload=payload)

    def delete_subscription(self, subscription_id):
        return self._request("DELETE", f"/subscriptions/{subscription_id}")

    def update_subscription_credit_card(self, subscription_id, payload):
        """Troca o cartão da assinatura sem gerar cobrança imediata —
        forma RECOMENDADA pela Asaas pra atualizar dados de cartão
        (não exige tokenização habilitada, diferente de editar valor/
        vencimento da assinatura)."""
        return self._request(
            "PUT", f"/subscriptions/{subscription_id}/creditCard",
            payload=payload, timeout=60,
        )

    def list_subscription_payments(self, subscription_id, params=None):
        return self._request(
            "GET", f"/subscriptions/{subscription_id}/payments", params=params
        )

    def generate_subscription_booklet(self, subscription_id):
        """Gera o carnê (PDF com todas as cobranças) da assinatura."""
        return self._request(
            "GET", f"/subscriptions/{subscription_id}/paymentBook"
        )

    # ------------------------------------------------------------------
    # Nota fiscal automática por assinatura
    # ------------------------------------------------------------------
    def create_subscription_invoice_settings(self, subscription_id, payload):
        """Configura emissão automática de nota fiscal pra TODA cobrança
        futura gerada por esta assinatura — configura uma vez, a Asaas
        emite sozinha a cada cobrança, sem precisar chamar 'agendar
        nota fiscal' manualmente toda vez.

        effectiveDatePeriod: ON_PAYMENT_CONFIRMATION | ON_PAYMENT_DUE_DATE |
            BEFORE_PAYMENT_DUE_DATE | ON_DUE_DATE_MONTH | ON_NEXT_MONTH
        daysBeforeDueDate: obrigatório só se BEFORE_PAYMENT_DUE_DATE
            (valores válidos: 5, 10, 15, 30 ou 60)
        """
        return self._request(
            "POST", f"/subscriptions/{subscription_id}/invoiceSettings", payload=payload
        )

    def get_subscription_invoice_settings(self, subscription_id):
        return self._request("GET", f"/subscriptions/{subscription_id}/invoiceSettings")

    def update_subscription_invoice_settings(self, subscription_id, payload):
        return self._request(
            "PUT", f"/subscriptions/{subscription_id}/invoiceSettings", payload=payload
        )

    def remove_subscription_invoice_settings(self, subscription_id):
        return self._request("DELETE", f"/subscriptions/{subscription_id}/invoiceSettings")

    # ------------------------------------------------------------------
    # Payment Links
    # ------------------------------------------------------------------
    def create_payment_link(self, payload):
        return self._request("POST", "/paymentLinks", payload=payload)

    def get_payment_link(self, link_id):
        return self._request("GET", f"/paymentLinks/{link_id}")

    def delete_payment_link(self, link_id):
        return self._request("DELETE", f"/paymentLinks/{link_id}")

    # ------------------------------------------------------------------
    # Webhooks
    # ------------------------------------------------------------------
    def list_webhooks(self):
        return self._request("GET", "/webhooks")

    def create_webhook(self, payload):
        return self._request("POST", "/webhooks", payload=payload)

    # ------------------------------------------------------------------
    # Notas Fiscais (NFS-e)
    # ------------------------------------------------------------------
    def schedule_invoice(self, payload):
        """Agenda/cria uma nota fiscal. Exige pelo menos um de:
        payment, installment ou customer no payload, além de
        serviceDescription, value, effectiveDate e taxes."""
        return self._request("POST", "/invoices", payload=payload)

    def get_invoice(self, invoice_id):
        return self._request("GET", f"/invoices/{invoice_id}")

    def list_invoices(self, params=None):
        return self._request("GET", "/invoices", params=params)

    def update_invoice(self, invoice_id, payload):
        return self._request("PUT", f"/invoices/{invoice_id}", payload=payload)

    def authorize_invoice(self, invoice_id):
        """Emite imediatamente uma nota fiscal agendada pra data futura."""
        return self._request("POST", f"/invoices/{invoice_id}/authorize")

    def cancel_invoice(self, invoice_id):
        return self._request("POST", f"/invoices/{invoice_id}/cancel")

    def list_municipal_options(self):
        """Consulta o que a prefeitura do município da conta exige pra
        emissão de nota (tipo de autenticação, se exige regime especial
        de tributação, item de lista de serviço etc.). Deve ser o
        PRIMEIRO passo da integração fiscal — a resposta indica quais
        campos são obrigatórios no create_or_update_fiscal_info."""
        return self._request("GET", "/fiscalInfo/municipalOptions")

    def list_municipal_services(self, description=None, limit=100, offset=0):
        """Lista os serviços municipais disponíveis — necessário pra
        saber o código de serviço a informar ao agendar uma nota.
        Alguns municípios (Portal Nacional) não retornam essa lista;
        nesse caso o código precisa ser informado manualmente via
        municipalServiceCode."""
        params = {"limit": limit, "offset": offset}
        if description:
            params["description"] = description
        return self._request("GET", "/fiscalInfo/services", params=params)

    def get_fiscal_info(self):
        """Configuração fiscal atual da conta."""
        return self._request("GET", "/fiscalInfo/")

    def create_or_update_fiscal_info(self, payload):
        """Cadastra/atualiza a configuração fiscal da conta. Consulte
        list_municipal_options() antes — os campos obrigatórios variam
        por município (alguns exigem certificado digital, outros
        usuário/senha ou token)."""
        return self._request("POST", "/fiscalInfo/", payload=payload)

    # ------------------------------------------------------------------
    # Notificações (régua de cobrança automática)
    # ------------------------------------------------------------------
    def list_customer_notifications(self, customer_id):
        """Lista as notificações do cliente — a Asaas cria um conjunto
        fixo automaticamente ao cadastrar o cliente (uma por tipo de
        evento: cobrança criada, recebida, vencida, aviso de
        vencimento etc.). Não dá pra criar/excluir, só ajustar."""
        return self._request("GET", f"/customers/{customer_id}/notifications")

    def update_notification(self, notification_id, payload):
        """Ajusta UMA notificação — enabled, canais (email/SMS/
        WhatsApp/voz) pra você e pro cliente, e scheduleOffset (só
        usado no aviso de vencimento — quantos dias antes avisar)."""
        return self._request("PUT", f"/notifications/{notification_id}", payload=payload)
