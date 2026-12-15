# -*- coding: utf-8 -*-
"""Pacote 0811p, grupo A4 (12/11/2026): correções que a suíte do Odoo 20 já fez no WhatsApp.

* **WPP-1** — remetente `@lid` da Evolution. Desde a migração do WhatsApp para LID, o `remoteJid`
  pode chegar como `xxxx@lid`; o celular, quando a Evolution o conhece, vem em `remoteJidAlt` ou
  `senderPn`. O webhook cortava no "@" e usava os dígitos do LID como telefone: o "PARAR" ficava
  gravado no LID e o paciente continuava recebendo no celular. Agora o remetente sai de uma função
  só (`WlWebhookController._evo_remetente`); sem celular resolvido, nada é gravado pelo LID.
* **WPP-2** — o webhook não engole conflito de concorrência. O `except Exception` respondia 200 e o
  `retrying()` do Odoo nunca repetia a requisição: a resposta do paciente sumia em silêncio. Agora o
  conflito sobe (o Odoo repete); o resto continua 200 — também na Meta, que respondia 500 a qualquer
  erro (e a Meta desliga o webhook depois de muitas falhas).
* **WPP-3** (parte do provedor) — tempo de leitura esgotado, conexão caída no meio e 5xx num ENVIO
  viram `WlProviderError(uncertain=True)`: a mensagem pode ter saído. Conexão que nem abriu (recusa,
  DNS, tempo de conexão) continua "nada saiu".
* **WPP-4** — a resposta automática ao "PARAR" sai por `send_text_safe` (modo teste, teto, log, modo
  restrito), não pelo provedor direto.

Vermelhos contra `6baf1a3`.
"""
import hashlib
import hmac
import json
from unittest.mock import MagicMock, patch

import requests
from urllib3.exceptions import MaxRetryError, NewConnectionError

from odoo.exceptions import ConcurrencyError
from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.whatsapp_mkt.controllers.wl_meta_webhook import WlMetaWebhookController
from odoo.addons.whatsapp_mkt.controllers.wl_webhook import WlWebhookController
from odoo.addons.whatsapp_mkt.models.wl_conexao import FALHA_CONEXAO, classificar_falha
from odoo.addons.whatsapp_mkt.models.wl_provider import (
    EvolutionProvider, MetaProvider, WlProviderError)

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"
POST = "odoo.addons.whatsapp_mkt.models.wl_provider.requests.post"
TENTATIVAS = "odoo.service.model.MAX_TRIES_ON_CONCURRENCY_FAILURE"
LID = "201234567890123@lid"


def _conexao_recusada():
    motivo = NewConnectionError(None, "Failed to establish a new connection: [Errno 111] refused")
    return requests.exceptions.ConnectionError(MaxRetryError(None, "/message/sendText/x", motivo))


def _resposta(status, corpo=b""):
    resposta = MagicMock(status_code=status, content=corpo, text=corpo.decode())
    try:
        resposta.json.return_value = json.loads(corpo) if corpo else {}
    except ValueError as erro:      # corpo que não é JSON: como o `requests` de verdade
        resposta.json.side_effect = erro
    return resposta


# ══════════════════════════════════════════════════════════════════════
# WPP-1 — o remetente
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "whatsapp_mkt", "wl_lote_a4")
class TestRemetenteEvolution(TransactionCase):

    def _remetente(self, data):
        return WlWebhookController._evo_remetente(data)

    def test_telefone_do_remote_jid(self):
        self.assertEqual(self._remetente({"key": {"remoteJid": "5548999990081@s.whatsapp.net"}}),
                         "5548999990081")
        self.assertEqual(self._remetente({"key": {"remoteJid": "5548999990081@c.us"}}),
                         "5548999990081")

    def test_lid_resolvido_pelo_sender_pn(self):
        self.assertEqual(self._remetente({"key": {
            "remoteJid": LID, "senderPn": "5548999990081@s.whatsapp.net"}}), "5548999990081")
        self.assertEqual(self._remetente({"key": {"remoteJid": LID},
                                          "senderPn": "5548999990081@s.whatsapp.net"}),
                         "5548999990081")

    def test_lid_resolvido_pelo_remote_jid_alt(self):
        self.assertEqual(self._remetente({"key": {
            "remoteJid": LID, "remoteJidAlt": "5548999990081@s.whatsapp.net"}}), "5548999990081")
        self.assertEqual(self._remetente({"key": {"remoteJid": LID},
                                          "remoteJidAlt": "5548999990081@s.whatsapp.net"}),
                         "5548999990081")

    def test_lid_sem_telefone_nao_vira_telefone(self):
        self.assertFalse(self._remetente({"key": {"remoteJid": LID}}))
        self.assertFalse(self._remetente({"key": {}}))

    def test_numero_sem_sufixo_continua_valendo(self):
        """O formato antigo (só dígitos) que a rota já aceitava."""
        self.assertEqual(self._remetente({"key": {"remoteJid": "5548999990081"}}),
                         "5548999990081")


class _WebhookEvolution:

    SEGREDO = "segredo-a4"

    @classmethod
    def _parametros(cls, **extra):
        ICP = cls.env["ir.config_parameter"].sudo()
        valores = {"wl.webhook_secret": cls.SEGREDO, "wl.meta_app_secret": "segredo-meta-a4",
                   "gz_whatsapp.modo_envio": "normal", "wl.test_mode": "False",
                   "wl.test_phone": "", "wl.max_per_hour": "0", "wl.opt_out_auto_reply": ""}
        valores.update(extra)
        for chave, valor in valores.items():
            ICP.set_param(chave, valor)

    def _evolution(self, corpo):
        resposta = self.url_open("/wl/webhook/evolution?token=%s" % self.SEGREDO,
                                 data=json.dumps(corpo),
                                 headers={"Content-Type": "application/json"})
        self.env.invalidate_all()
        return resposta

    def _mensagem(self, key, texto, **topo):
        return self._evolution({"event": "messages.upsert", "data": dict(
            {"key": dict({"fromMe": False}, **key), "message": {"conversation": texto}}, **topo)})

    def _meta(self, corpo):
        bruto = json.dumps(corpo)
        assinatura = hmac.new(b"segredo-meta-a4", bruto.encode(), hashlib.sha256).hexdigest()
        resposta = self.url_open("/wl/webhook/meta", data=bruto, headers={
            "Content-Type": "application/json", "X-Hub-Signature-256": "sha256=" + assinatura})
        self.env.invalidate_all()
        return resposta

    @staticmethod
    def _meta_texto(telefone, texto):
        return {"entry": [{"changes": [{"value": {"messages": [{
            "from": telefone, "type": "text", "text": {"body": texto}}]}}]}]}


@tagged("post_install", "-at_install", "whatsapp_mkt", "wl_lote_a4")
class TestOptOutPeloLid(_WebhookEvolution, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._parametros()

    def test_parar_pelo_lid_vale_para_o_celular(self):
        resposta = self._mensagem({"remoteJid": LID,
                                   "senderPn": "5548999990081@s.whatsapp.net"}, "PARAR")
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(self.env["wl.consent"].is_blocked("5548999990081"),
                        "o PARAR do paciente ficava gravado no LID e ele continuava recebendo")
        self.assertFalse(self.env["wl.consent"].search([("phone", "like", "201234567890123")]))

    def test_lid_sem_telefone_nao_grava_nada(self):
        resposta = self._mensagem({"remoteJid": LID}, "PARAR")
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(self.env["wl.consent"].search([("phone", "like", "201234567890123")]),
                         "o LID não é telefone: opt-out gravado nele não protege ninguém")
        self.assertFalse(self.env["wl.lead"].search([("phone", "like", "201234567890123")]),
                         "nascia um contato com o LID no lugar do telefone")


# ══════════════════════════════════════════════════════════════════════
# WPP-2 — conflito de concorrência sobe; o resto continua 200
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "whatsapp_mkt", "wl_lote_a4")
class TestWebhookConcorrencia(_WebhookEvolution, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._parametros()

    def _com_erro(self, alvo, metodo, erro):
        return patch.object(alvo, metodo, side_effect=erro), patch(TENTATIVAS, 1)

    @mute_logger("odoo.http", "odoo.service.model")
    def test_evolution_conflito_sobe_para_o_odoo_repetir(self):
        erro, tentativas = self._com_erro(WlWebhookController, "_handle_message",
                                          ConcurrencyError("conflito no teste"))
        with erro as tratar, tentativas:
            resposta = self._mensagem({"remoteJid": "5548999990083@s.whatsapp.net"}, "1")
        tratar.assert_called_once()
        self.assertEqual(resposta.status_code, 500,
                         "o conflito era engolido com 200 e o Odoo nunca repetia a requisição")

    @mute_logger("odoo.addons.whatsapp_mkt.controllers.wl_webhook")
    def test_evolution_erro_comum_continua_200(self):
        with patch.object(WlWebhookController, "_handle_message",
                          side_effect=ValueError("payload estranho")):
            resposta = self._mensagem({"remoteJid": "5548999990083@s.whatsapp.net"}, "1")
        self.assertEqual(resposta.status_code, 200)

    @mute_logger("odoo.http", "odoo.service.model")
    def test_evolution_conflito_no_ack_sobe(self):
        Destinatario = type(self.env["wl.campaign.recipient"])
        with patch.object(Destinatario, "search", side_effect=ConcurrencyError("conflito")), \
                patch(TENTATIVAS, 1):
            resposta = self._evolution({"event": "messages.update",
                                        "data": {"keyId": "ABC123", "status": 3}})
        self.assertEqual(resposta.status_code, 500,
                         "o ACK também engolia o conflito (`except Exception` próprio)")

    @mute_logger("odoo.http", "odoo.service.model")
    def test_meta_conflito_sobe_para_o_odoo_repetir(self):
        with patch.object(WlMetaWebhookController, "_tratar_recebida",
                          side_effect=ConcurrencyError("conflito")), patch(TENTATIVAS, 1):
            resposta = self._meta(self._meta_texto("5548999990083", "1"))
        self.assertEqual(resposta.status_code, 500)

    @mute_logger("odoo.addons.whatsapp_mkt.controllers.wl_meta_webhook", "odoo.http")
    def test_meta_erro_comum_responde_200(self):
        """A docstring já dizia "sempre 200" (a Meta desliga o webhook depois de muitas falhas),
        mas nada protegia o laço: qualquer erro virava 500."""
        with patch.object(WlMetaWebhookController, "_tratar_recebida",
                          side_effect=ValueError("payload estranho")):
            resposta = self._meta(self._meta_texto("5548999990083", "1"))
        self.assertEqual(resposta.status_code, 200)


# ══════════════════════════════════════════════════════════════════════
# WPP-4 — a resposta ao "PARAR" pela porta segura
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "whatsapp_mkt", "wl_lote_a4")
class TestRespostaAoParar(_WebhookEvolution, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._parametros(**{"wl.opt_out_auto_reply": "Pronto, você saiu da lista."})

    def _provedor(self):
        provedor = MagicMock()
        provedor.send_text.return_value = {"provider_message_id": "a4"}
        return provedor

    def test_evolution_modo_teste_vai_ao_numero_de_teste(self):
        self._parametros(**{"wl.opt_out_auto_reply": "Pronto, você saiu da lista.",
                            "wl.test_mode": "True", "wl.test_phone": "5548999990099"})
        provedor = self._provedor()
        with patch(PROVEDOR, return_value=provedor):
            self._mensagem({"remoteJid": "5548999990084@s.whatsapp.net"}, "PARAR")
        self.assertTrue(self.env["wl.consent"].is_blocked("5548999990084"))
        provedor.send_text.assert_called_once()
        destino, corpo = provedor.send_text.call_args[0]
        self.assertEqual(destino, "5548999990099",
                         "em homologação a resposta ia ao número REAL do paciente")
        self.assertIn("[TESTE p/", corpo)

    def test_meta_modo_teste_vai_ao_numero_de_teste(self):
        self._parametros(**{"wl.opt_out_auto_reply": "Pronto, você saiu da lista.",
                            "wl.test_mode": "True", "wl.test_phone": "5548999990099"})
        provedor = self._provedor()
        with patch(PROVEDOR, return_value=provedor):
            self._meta(self._meta_texto("5548999990085", "PARAR"))
        self.assertTrue(self.env["wl.consent"].is_blocked("5548999990085"))
        provedor.send_text.assert_called_once()
        self.assertEqual(provedor.send_text.call_args[0][0], "5548999990099")

    def test_resposta_registrada_no_log_do_teto(self):
        provedor = self._provedor()
        with patch(PROVEDOR, return_value=provedor):
            self._mensagem({"remoteJid": "5548999990086@s.whatsapp.net"}, "PARAR")
        provedor.send_text.assert_called_once()
        self.assertTrue(self.env["wl.send.log"].search([("source", "=", "wl_optout")]),
                        "a resposta saía sem passar pelo teto nem pelo log")

    def test_restrito_nao_responde(self):
        self._parametros(**{"wl.opt_out_auto_reply": "Pronto, você saiu da lista.",
                            "gz_whatsapp.modo_envio": "restrito"})
        provedor = self._provedor()
        with patch(PROVEDOR, return_value=provedor):
            self._mensagem({"remoteJid": "5548999990087@s.whatsapp.net"}, "PARAR")
            self._meta(self._meta_texto("5548999990088", "PARAR"))
        self.assertTrue(self.env["wl.consent"].is_blocked("5548999990087"))
        self.assertTrue(self.env["wl.consent"].is_blocked("5548999990088"))
        provedor.send_text.assert_not_called()


# ══════════════════════════════════════════════════════════════════════
# WPP-3 — o provedor diz quando a mensagem PODE ter saído
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "whatsapp_mkt", "wl_lote_a4")
class TestEnvioIndefinido(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ICP = cls.env["ir.config_parameter"].sudo()
        for chave, valor in (("gz_whatsapp.modo_envio", "normal"),
                             ("wl.evolution_url", "https://evolution.invalido"),
                             ("wl.evolution_key", "chave"), ("wl.evolution_instance", "inst"),
                             ("wl.meta_access_token", "token"),
                             ("wl.meta_phone_number_id", "123")):
            ICP.set_param(chave, valor)

    def _erro(self, provedor, efeito, envio="send_text"):
        with patch(POST, **efeito), self.assertRaises(WlProviderError) as erro:
            if envio == "send_text":
                provedor.send_text("5548999990089", "oi")
            else:
                provedor.send_interactive_buttons("5548999990089", "oi", [{"id": "a", "title": "A"}])
        return erro.exception

    def test_evolution_tempo_de_leitura_esgotado_pode_ter_saido(self):
        erro = self._erro(EvolutionProvider(self.env),
                          {"side_effect": requests.exceptions.ReadTimeout("Read timed out.")})
        self.assertTrue(erro.uncertain)

    def test_evolution_conexao_caida_no_meio_pode_ter_saido(self):
        erro = self._erro(EvolutionProvider(self.env), {"side_effect": (
            requests.exceptions.ConnectionError("Connection aborted.", "RemoteDisconnected"))})
        self.assertTrue(erro.uncertain)
        self.assertEqual(classificar_falha(str(erro)), FALHA_CONEXAO,
                         "o disjuntor do código continua vendo falha de conexão")

    def test_evolution_conexao_recusada_nada_saiu(self):
        erro = self._erro(EvolutionProvider(self.env), {"side_effect": _conexao_recusada()})
        self.assertFalse(erro.uncertain)
        self.assertEqual(classificar_falha(str(erro)), FALHA_CONEXAO)

    def test_evolution_erro_do_servidor_pode_ter_saido(self):
        erro = self._erro(EvolutionProvider(self.env),
                          {"return_value": _resposta(502, b"Bad Gateway")})
        self.assertTrue(getattr(erro, "uncertain", False))
        self.assertEqual(classificar_falha(str(erro)), FALHA_CONEXAO)

    def test_evolution_recusa_4xx_nada_saiu(self):
        erro = self._erro(EvolutionProvider(self.env),
                          {"return_value": _resposta(400, b'{"message": "bad"}')})
        self.assertFalse(getattr(erro, "uncertain", False))

    def test_meta_tempo_esgotado_nos_botoes_pode_ter_saido(self):
        erro = self._erro(MetaProvider(self.env),
                          {"side_effect": requests.exceptions.ReadTimeout("Read timed out.")},
                          envio="botoes")
        self.assertTrue(erro.uncertain)

    def test_meta_erro_do_servidor_pode_ter_saido(self):
        erro = self._erro(MetaProvider(self.env), {"return_value": _resposta(500, b"{}")})
        self.assertTrue(getattr(erro, "uncertain", False))
