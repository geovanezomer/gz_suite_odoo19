# -*- coding: utf-8 -*-
"""Gatilhos (webhooks) da Focus NFe.

**Por que existir, se o cron já consulta.** A documentação da Focus é
explícita: *"Para verificar se a nota já foi autorizada, você terá que
efetuar uma consulta ou se utilizar de webhooks (gatilhos)"*.

O cron funciona — trata a referência órfã, tem teto de 50 por rodada e
corte em 3 dias. O que ele não dá é **tempo**: uma nota autorizada dez
segundos depois do envio só aparece no Odoo na próxima rodada, e o
operador que está olhando a tela conclui que falhou.

O webhook resolve isso e reduz chamadas. Mas ele **não substitui** o
cron: gatilho perdido é gatilho perdido, e a Focus tem
`reenviar_hook_nfsen` justamente porque isso acontece. Os dois juntos —
webhook para a maioria, cron como rede.

## Segurança

A rota é pública por necessidade: quem chama é a Focus, não um usuário
logado. Então a autenticação é por **token na URL**, gerado por empresa
e conferido em tempo constante.

Sem isso, qualquer um que descobrisse o endereço marcaria notas como
autorizadas. Um documento fiscal falsamente autorizado é pior que uma
nota que não saiu: a contabilidade passa a afirmar algo que a
prefeitura não confirma.

## Idempotência

O mesmo gatilho pode chegar duas vezes — a Focus reenvia quando não
recebe 200. `_process_fiscal_authorized` já é idempotente (não recria
anexo se o `pdf_id` existe), mas a checagem de estado evita o trabalho
inteiro e, principalmente, evita uma segunda mensagem no chatter
dizendo que a nota foi autorizada de novo.
"""
import hmac
import json
import logging

import psycopg2

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class FocusWebhookController(http.Controller):

    @http.route(
        "/gz/focus/webhook/<string:token>",
        type="http", auth="public", methods=["POST"], csrf=False,
    )
    def gz_focus_webhook(self, token, **kwargs):
        """Recebe a notificação de mudança de status da Focus.

        Devolve 200 em quase todo caso, e isso é deliberado: qualquer
        outro código faz a Focus reenviar, e reenvio de um gatilho que
        não vamos conseguir processar só multiplica o problema.

        As exceções são 403 (token inválido — não somos o destino) e
        500 (falha nossa ao processar — aí o reenvio ajuda).
        """
        empresa = self._gz_empresa_do_token(token)
        if not empresa:
            _logger.warning("Focus webhook: token inválido.")
            return request.make_response("forbidden", status=403)

        try:
            bruto = request.httprequest.get_data(as_text=True) or "{}"
            dados = json.loads(bruto)
        except ValueError:
            _logger.warning("Focus webhook: payload não é JSON.")
            return request.make_response("invalid payload", status=400)

        ref = dados.get("ref") or dados.get("referencia")
        status = (dados.get("status") or "").strip()
        if not ref:
            _logger.info("Focus webhook sem ref — ignorado. Status: %s",
                         status)
            return request.make_response("no ref", status=200)

        try:
            processado = self._gz_processar(empresa, ref, status, dados)
        except Exception:  # noqa: BLE001
            _logger.exception(
                "Focus webhook: falha ao processar ref=%s status=%s",
                ref, status)
            # ROLLBACK antes do 500. Capturar a exceção e responder não
            # desfaz nada: o Odoo commita a transação ao devolver a
            # resposta, porque do ponto de vista dele nada falhou — nós
            # engolimos o erro. O reenvio da Focus encontraria a fatura
            # meio processada.
            request.env.cr.rollback()
            # 500 pede reenvio: a falha é nossa, e o gatilho vale.
            return request.make_response("error", status=500)

        return request.make_response(
            "ok" if processado else "ignored", status=200)

    # ── Autenticação ─────────────────────────────────────────────────

    def _gz_empresa_do_token(self, token):
        """Empresa cujo token bate, comparado em tempo constante.

        `hmac.compare_digest` em vez de `==`: comparação comum vaza o
        número de caracteres corretos pelo tempo de resposta, e um
        atacante com paciência descobre o token byte a byte.
        """
        if not token or len(token) < 16:
            return None
        Empresa = request.env["res.company"].sudo()
        for empresa in Empresa.search(
                [("l10n_br_focus_webhook_token", "!=", False)]):
            if hmac.compare_digest(
                    empresa.l10n_br_focus_webhook_token or "", token):
                return empresa
        return None

    # ── Processamento ────────────────────────────────────────────────

    def _gz_processar(self, empresa, ref, status, dados):
        """Aplica o status à fatura. Devolve True se algo mudou."""
        Move = request.env["account.move"].sudo()
        fatura = Move.search([
            ("company_id", "=", empresa.id),
            "|",
            ("l10n_br_fiscal_ref_seq", "=", ref),
            ("l10n_br_fiscal_ref", "=", ref),
        ], limit=1)
        if not fatura:
            _logger.info(
                "Focus webhook: ref=%s não corresponde a fatura nenhuma "
                "em %s — ignorado.", ref, empresa.name)
            return False
        # Uma tela de cada vez (02/10/2026): se o "Enviar" ou o cancelamento
        # está com a fatura aberta (travada em _gz_travar_fiscal), quem está
        # na tela aplica o resultado. Mexer aqui ao mesmo tempo fazia as duas
        # gravações colidirem, e o Odoo repetia a ação da tela com uma
        # mensagem de erro sobre algo que tinha dado certo. A rotina de 5
        # minutos confere o que ficar pendente.
        try:
            with request.env.cr.savepoint():
                request.env.cr.execute(
                    "SELECT id FROM account_move WHERE id = %s FOR UPDATE NOWAIT", (fatura.id,))
        except psycopg2.errors.LockNotAvailable:
            _logger.info("Focus webhook: %s em uso por uma ação na tela (ref=%s) — "
                         "não mexe; a tela aplica o resultado.", fatura.name, ref)
            return False
        fatura.invalidate_recordset()
        if not fatura.l10n_br_fiscal_ref and fatura.l10n_br_fiscal_ref_seq == ref:
            # Achada pela RESERVA, antes de o "Enviar" gravar a referência
            # (02/10/2026, NFS-e 39 da ICARÁ): grava aqui, para a nota nunca
            # ficar autorizada sem referência.
            fatura.l10n_br_fiscal_ref = ref

        # Idempotência: gatilho repetido não refaz o trabalho nem posta
        # uma segunda mensagem dizendo que a nota foi autorizada.
        # CONFIRMA NA FOCUS ANTES DE MUDAR ESTADO (22/09/2026).
        #
        # O corpo do gatilho era aplicado como verdade. O token protege a
        # rota, mas viaja NA URL — e URL vai para o log de acesso do
        # nginx. Quem lesse o log poderia mandar:
        #   * "cancelado"        → a fatura destrava button_draft/cancel
        #                          com a NFS-e ainda válida na prefeitura;
        #   * "erro_autorizacao" → o operador segue a mensagem, clica
        #                          Reemitir, e a referência nova gera a
        #                          SEGUNDA NFS-e de uma nota autorizada.
        #
        # A consulta é um GET à mesma API que o ramo "autorizado" já
        # chamava (para baixar PDF e XML) — custo pequeno perto de um
        # documento fiscal indevido. O status que vale é o da consulta;
        # divergência fica no log com os dois lados.
        if status in ("autorizado", "cancelado", "erro_autorizacao",
                      "nao_autorizado"):
            client = empresa._get_fiscal_api_client()
            consulta = client.consult_nfse(fatura.l10n_br_fiscal_ref or ref)
            real = (consulta or {}).get("status") or ""
            if real != status:
                _logger.warning(
                    "Focus webhook: gatilho diz '%s' para ref=%s, a "
                    "consulta diz '%s' — vale a consulta.",
                    status, ref, real)
            status, dados = real, consulta

        if status == "autorizado" and \
                fatura.l10n_br_fiscal_state == "authorized":
            return False
        if status == "cancelado" and \
                fatura.l10n_br_fiscal_state == "cancelled":
            return False

        if status == "autorizado":
            client = empresa._get_fiscal_api_client()
            fatura._process_fiscal_authorized(client, dados)
            _logger.info("Focus webhook: %s autorizada por gatilho.",
                         fatura.name)
            return True

        if status == "cancelado":
            fatura.write({"l10n_br_fiscal_state": "cancelled"})
            fatura.message_post(
                body="NFS-e cancelada — informado por gatilho da Focus.")
            return True

        if status in ("erro_autorizacao", "nao_autorizado"):
            erros = dados.get("erros") or []
            mensagens = [e.get("mensagem", str(e)) for e in erros] \
                or [dados.get("mensagem", "")]
            fatura.write({"l10n_br_fiscal_state": "error"})
            fatura._gz_avisar_erro_fiscal("; ".join(mensagens)[:300])
            fatura.message_post(body=(
                "❌ Recusada pela prefeitura (gatilho):<br/>%s<br/><br/>"
                "Corrija o apontado e use <b>Reemitir</b> — a referência "
                "atual será descartada e a nota receberá uma nova."
            ) % "<br/>".join(m for m in mensagens if m))
            return True

        # `processando_autorizacao` e desconhecidos: nada a fazer, mas
        # registrado. A Focus pode criar status novos, e engolir em
        # silêncio esconderia a novidade.
        _logger.info(
            "Focus webhook: status '%s' para ref=%s sem tratamento "
            "específico.", status, ref)
        return False
