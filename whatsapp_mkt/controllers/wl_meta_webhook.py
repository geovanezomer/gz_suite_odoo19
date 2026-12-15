# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Webhook da Meta Cloud API.

Por que existe um segundo webhook
---------------------------------
O módulo suporta dois provedores, mas só a Evolution tinha rota de
entrada. Quem usasse a API oficial ficava sem:

* **opt-out automático** — a mensagem "PARAR" do cliente nunca chegava
  ao sistema, e ele continuava recebendo. Para a Meta isso é o pior
  cenário possível: a métrica que derruba um número não é volume, é
  taxa de bloqueio por usuário.
* **janela de 24h** — sem registrar a mensagem recebida, o sistema não
  sabe que a conversa está aberta e manda template quando poderia
  mandar texto livre. Template custa mais e converte menos.
* **status de entrega** — enviado/entregue/lido nunca voltavam.

O formato é diferente do Evolution
----------------------------------
A Meta entrega `entry[].changes[].value` com listas separadas de
`messages` (recebidas) e `statuses` (confirmações). O Evolution manda um
evento por vez. Este controller traduz o formato da Meta para as mesmas
chamadas que o outro já fazia — a lógica de negócio é compartilhada, só
o desembrulho difere.

Verificação de assinatura
-------------------------
A Meta assina cada requisição com HMAC-SHA256 usando o App Secret. Sem
conferir, qualquer um que descubra a URL pode registrar opt-out de
terceiros ou forjar status de entrega. Diferente do token em query
string do Evolution, aqui a validação é criptográfica e cobre o corpo
inteiro. Sem App Secret configurado a rota RECUSA (pacote 0811n, ENG-09),
como o Evolution sem `wl.webhook_secret`.

Resposta a uma pergunta
-----------------------
`_tratar_resposta` é o gancho para quem perguntou alguma coisa (a clínica:
"Confirma sua presença?" com botões) receber a resposta antes do opt-out:
o `button_reply.id` e o texto vão ao módulo que estende. Aqui não trata nada.
"""
import hashlib
import hmac
import json
import logging

from odoo import http
from odoo.http import Response, request

from .wl_webhook import WlWebhookController, sobe_se_concorrencia

_logger = logging.getLogger(__name__)


class WlMetaWebhookController(http.Controller):

    # ------------------------------------------------------------------
    # Verificação inicial (GET) — a Meta chama uma vez ao configurar
    # ------------------------------------------------------------------
    @http.route("/wl/webhook/meta", type="http", auth="public",
                methods=["GET"], csrf=False)
    def meta_verify(self, **kwargs):
        """Handshake de verificação exigido pela Meta.

        Ela envia hub.challenge e espera o valor de volta em texto puro.
        Sem isso não é possível salvar a URL no painel do app.
        """
        token_esperado = request.env["ir.config_parameter"].sudo().get_param(
            "wl.meta_verify_token", "")
        if (kwargs.get("hub.mode") == "subscribe"
                and kwargs.get("hub.verify_token")
                and kwargs.get("hub.verify_token") == token_esperado):
            _logger.info("WL Meta: webhook verificado com sucesso.")
            return Response(kwargs.get("hub.challenge", ""), status=200)
        _logger.warning("WL Meta: verificação recusada — token divergente.")
        return Response("Forbidden", status=403)

    # ------------------------------------------------------------------
    # Eventos (POST)
    # ------------------------------------------------------------------
    @http.route("/wl/webhook/meta", type="http", auth="public",
                methods=["POST"], csrf=False)
    def meta_webhook(self, **kwargs):
        corpo = request.httprequest.get_data()
        if not self._assinatura_valida(corpo):
            return Response("Forbidden", status=403)

        try:
            dados = json.loads(corpo.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            _logger.warning("WL Meta: corpo inválido, ignorado.")
            return Response("OK", status=200)

        env = request.env
        if not isinstance(dados, dict):
            _logger.warning("WL Meta: corpo inesperado, ignorado.")
            return Response("OK", status=200)
        for entrada in dados.get("entry", []):
            for mudanca in entrada.get("changes", []):
                valor = mudanca.get("value", {}) or {}
                for msg in valor.get("messages", []):
                    self._tratar_isolado(env, self._tratar_recebida, msg)
                for status in valor.get("statuses", []):
                    self._tratar_isolado(env, self._tratar_status, status)

        # Sempre 200: a Meta REENVIA o evento em caso de erro e, depois
        # de muitas falhas, desativa o webhook. Erro nosso não pode
        # derrubar a integração — logamos e seguimos. A exceção é o
        # conflito de concorrência (pacote 0811p, WPP-2): ele sobe, e o
        # Odoo repete a requisição inteira.
        return Response("OK", status=200)

    @staticmethod
    def _tratar_isolado(env, tratar, item):
        """Um evento (mensagem ou status) num savepoint. Pacote 0811p, WPP-2: antes nada protegia
        o laço — qualquer erro virava 500 (contra o "sempre 200" acima) e um evento ruim levava os
        outros da mesma entrega. Agora o erro comum desfaz só aquele evento e vai ao log; o
        conflito de concorrência sobe para o `retrying()` do Odoo."""
        try:
            with env.cr.savepoint():
                tratar(env, item)
        except Exception as erro:  # noqa: BLE001 — um evento ruim não derruba a entrega
            sobe_se_concorrencia(erro)
            _logger.exception("WL Meta: falha ao tratar um evento (ignorado; o resto segue).")

    # ------------------------------------------------------------------
    def _assinatura_valida(self, corpo):
        """Confere o HMAC-SHA256 do cabeçalho X-Hub-Signature-256.

        Sem App Secret configurado, RECUSA (pacote 0811n, ENG-09). Antes
        aceitava "para não travar quem está configurando pela primeira
        vez" — a docstring dizia "mesma decisão do Evolution", e o
        Evolution já recusava: com o provedor Evolution em uso, a rota da
        Meta ficava aberta e registrava opt-out de qualquer número (o
        paciente deixava de receber lembrete). O handshake GET da
        configuração não passa por aqui.
        """
        segredo = request.env["ir.config_parameter"].sudo().get_param(
            "wl.meta_app_secret", "")
        if not segredo:
            _logger.warning(
                "WL Meta: `wl.meta_app_secret` não está configurado — "
                "requisição recusada.")
            return False

        recebida = request.httprequest.headers.get("X-Hub-Signature-256", "")
        if not recebida.startswith("sha256="):
            _logger.warning("WL Meta: requisição sem assinatura.")
            return False

        esperada = hmac.new(
            segredo.encode("utf-8"), corpo, hashlib.sha256).hexdigest()
        # compare_digest e não ==: comparação comum vaza informação pelo
        # tempo de execução e permite descobrir a assinatura byte a byte.
        if not hmac.compare_digest(esperada, recebida[len("sha256="):]):
            _logger.warning("WL Meta: assinatura inválida — requisição "
                            "rejeitada.")
            return False
        return True

    def _tratar_recebida(self, env, msg):
        """Mensagem do cliente: abre a janela de 24h e checa opt-out."""
        telefone = msg.get("from", "")
        if not telefone:
            return

        # touch_inbound é o que mantém a janela de 24h correta — sem
        # ele o sistema manda template para quem está em conversa
        # aberta, gastando template à toa.
        env["wl.lead"].sudo().touch_inbound(telefone)

        texto = botao_id = ""
        if msg.get("type") == "text":
            texto = (msg.get("text", {}) or {}).get("body", "")
        elif msg.get("type") == "button":
            # Botão de "Parar promoções" que a Meta acrescenta às
            # mensagens de marketing — o payload traz o texto do botão.
            botao = msg.get("button", {}) or {}
            texto, botao_id = botao.get("text", ""), botao.get("payload", "")
        elif msg.get("type") == "interactive":
            interativo = msg.get("interactive", {}) or {}
            resposta = interativo.get("button_reply", {}) or {}
            botao_id = resposta.get("id", "")
            texto = (resposta.get("title")
                     or (interativo.get("list_reply", {}) or {}).get("title")
                     or "")
        if not texto and not botao_id:
            return

        # Resposta a uma pergunta (a confirmação da consulta) vem antes do
        # opt-out: "Remarcar" não é pedido de saída.
        if self._tratar_resposta(env, telefone, texto, botao_id):
            return
        if not texto:
            return

        if WlWebhookController._e_pedido_de_saida(env, texto):
            env["wl.consent"].sudo().set_state(
                telefone, "opted_out",
                source="Palavra-chave no WhatsApp (Meta)")
            _logger.info("WL Meta: opt-out registrado → %s", telefone)
            # WPP-4: pela porta segura (modo restrito, modo teste, teto e log), como o Evolution.
            WlWebhookController._responder_opt_out(env, telefone)

    def _tratar_resposta(self, env, telefone, texto, botao_id):
        """Gancho: True se um módulo reconheceu a mensagem como resposta a
        uma pergunta dele e a tratou. Aqui ninguém perguntou nada."""
        return False

    def _tratar_status(self, env, status):
        """Confirmação de entrega, leitura ou falha.

        Sem isto o painel mostra "enviado" para sempre, e mensagem que
        falhou não é distinguida de mensagem entregue — o que esconde
        justamente o sinal de número com problema.
        """
        externo = status.get("id")
        if not externo:
            return
        mapa = {
            "sent": "sent",
            "delivered": "delivered",
            "read": "read",
            "failed": "failed",
        }
        novo = mapa.get(status.get("status"))
        if not novo:
            return

        destinatario = env["wl.campaign.recipient"].sudo().search(
            [("provider_message_id", "=", externo)], limit=1)
        if not destinatario:
            return

        vals = {"state": novo}
        if novo == "failed":
            erros = status.get("errors") or []
            if erros:
                vals["error_message"] = str(
                    erros[0].get("title") or erros[0])[:500]
        destinatario.write(vals)
