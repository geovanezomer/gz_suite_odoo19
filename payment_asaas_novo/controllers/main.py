# -*- coding: utf-8 -*-
import json
import logging

from odoo import http
from odoo.http import request

from ..models.payment_transaction import ConcurrentUpdateError

_logger = logging.getLogger(__name__)


class AsaasController(http.Controller):

    @http.route("/payment/asaas/webhook", type="http", auth="public", methods=["POST"], csrf=False)
    def asaas_webhook(self, **kwargs):
        try:
            raw = request.httprequest.get_data(as_text=True) or "{}"
            payload = json.loads(raw)
        except Exception:
            _logger.exception("Asaas webhook: payload inválido")
            return request.make_response("invalid payload", status=400)

        token = request.httprequest.headers.get("asaas-access-token") or \
            request.httprequest.headers.get("Asaas-Access-Token")

        # RECUSA ANTES DE BUSCAR.
        #
        # Sem header, `token` é None e o domínio vira `IS NULL` no SQL —
        # casando com qualquer provider cujo token esteja vazio. E é assim
        # que o módulo NASCE: o data cria o provider em `disabled`, e a
        # constraint que exige o token só vale para `enabled`/`test`.
        #
        # Na instalação padrão, portanto, um POST sem cabeçalho nenhum
        # passava pela autenticação e chegava ao processamento — que marca
        # transação como recebida e posta o account.payment.
        if not token:
            _logger.warning("Asaas webhook: requisição sem token de acesso.")
            return request.make_response("forbidden", status=403)

        # Compatibilidade: o módulo atual usa `asaas_novo`; `asaas` cobre bases antigas.
        # `state` no domínio porque provider desabilitado não deveria
        # aceitar gatilho — se ele foi desligado, foi por alguma razão.
        provider = request.env["payment.provider"].sudo().search(
            [
                ("code", "in", ["asaas_novo", "asaas"]),
                ("state", "in", ("enabled", "test")),
                ("asaas_webhook_token", "=", token),
            ],
            limit=1,
        )
        if not provider:
            _logger.warning("Asaas webhook: token inválido")
            return request.make_response("forbidden", status=403)

        # Idempotência ANTES de processar.
        #
        # O Asaas reenvia eventos — a documentação tem páginas sobre
        # "penalização de filas" e "fila pausada" justamente porque o
        # reprocessamento é comportamento normal. Sem este controle, um
        # `PAYMENT_RECEIVED` repetido posta o account.payment duas vezes:
        # o título fica pago em dobro e a conciliação acusa sobra.
        Evento = request.env["asaas.webhook.evento"].sudo()
        if not Evento.gz_registrar(payload):
            # Já processado. Devolver 200 é essencial: qualquer outro
            # código faz o Asaas reenviar, e o reenvio cairia no mesmo
            # lugar indefinidamente.
            return request.make_response("duplicate", status=200)

        try:
            # O provider que o TOKEN autenticou segue no contexto: quem
            # grava espelho (cobrança sem transação, nota fiscal) usa
            # este, e não "o primeiro Asaas ativo".
            request.env["payment.transaction"].sudo().with_context(
                asaas_provider_id=provider.id,
            )._asaas_process_webhook(payload)
        except ConcurrentUpdateError as exc:
            # O checkout do cliente esta mexendo nesta transacao agora.
            # Nao e erro: desfaz, libera o registro de idempotencia e
            # deixa o Asaas reenviar daqui a pouco. 409 em vez de 500
            # para nao poluir o log nem acumular penalizacao como falha.
            request.env.cr.rollback()
            Evento.search(
                [("event_id", "=", (payload or {}).get("id"))]).unlink()
            _logger.info("Asaas webhook adiado: %s", exc)
            return request.make_response("retry later", status=409)
        except Exception:
            _logger.exception("Asaas webhook: erro ao processar")
            # ROLLBACK PRIMEIRO.
            #
            # Sem ele, a escrita parcial de `_asaas_process_webhook`
            # COMMITAVA junto com o `return 500` — e a retentativa do Asaas
            # reprocessava por cima do que já estava gravado. O desenho da
            # idempotência (apagar o evento para que o reenvio tenha
            # efeito) só faz sentido se o efeito anterior tiver sido
            # desfeito de verdade.
            request.env.cr.rollback()
            # 500 faz o Asaas reenviar — que é o certo, porque o evento
            # não foi tratado. Mas o registro de idempotência já existe
            # e barraria a repetição, então ele é removido aqui para que
            # a retentativa tenha efeito.
            Evento.search(
                [("event_id", "=", (payload or {}).get("id"))]).unlink()
            return request.make_response("error", status=500)

        return request.make_response("ok", status=200)

    @http.route("/payment/asaas/return", type="http", auth="public", website=True, csrf=False)
    def asaas_return(self, **kwargs):
        # Tenta sincronizar o status da transação quando o usuário volta do Asaas.
        tx_sudo = request.env["payment.transaction"].sudo()
        tx = tx_sudo.browse()

        payment_id = kwargs.get("payment_id") or kwargs.get("paymentId") or kwargs.get("id")
        if payment_id:
            tx = tx_sudo.search([
                ("provider_code", "=", "asaas_novo"),
                ("asaas_payment_id", "=", payment_id),
            ], limit=1)

        if not tx:
            reference = kwargs.get("reference") or kwargs.get("externalReference")
            if reference:
                tx = tx_sudo.search([
                    ("provider_code", "=", "asaas_novo"),
                    ("reference", "=", reference),
                ], limit=1)

        if tx and tx.provider_id and tx.asaas_payment_id:
            try:
                data = tx.provider_id._get_asaas_client().get_payment(tx.asaas_payment_id)
                tx._asaas_apply_status(data.get("status") or "")
            except Exception:
                _logger.exception(
                    "Asaas return: erro ao sincronizar status da tx %s (%s)",
                    tx.reference,
                    tx.asaas_payment_id,
                )

        # Página de retorno após o pagador concluir o pagamento na fatura hospedada.
        return request.redirect("/payment/status")
