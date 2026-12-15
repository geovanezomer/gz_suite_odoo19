# -*- coding: utf-8 -*-
# Copyright (C) 2025 GZ Consultoria de Negócios & Investimentos
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Webhook complementar ao wl_webhook.py do Whats MKT.
#
# NÃO duplica o endpoint — em vez disso, registra um hook que o
# webhook principal do Whats MKT pode chamar. Na prática, o approach
# mais simples e robusto é: este controller escuta no mesmo endpoint
# /wl/webhook/evolution e o Odoo rota ambos (o Odoo chama todos os
# controllers registrados na mesma rota — NÃO é o caso: o Odoo usa
# o primeiro que encontra).
#
# Abordagem escolhida: herdar o controller do Whats MKT e estender
# _handle_direct_message para interceptar respostas de confirmação
# ANTES do processamento padrão.
#
# Upgrade clínico (T6): a resposta grava o selo ÚNICO de confirmação
# (`gz_confirmada`, do gz_clinica) por `gz_marcar_confirmacao`, com o
# canal WhatsApp. Antes gravava `wl_confirmacao`, um segundo campo que o
# resto do sistema (recepção, portal, app, API) não lia.
#
# Pacote 0811n (BUG-01, 11/11/2026): quem respondeu é achado pela chave do
# celular do núcleo, e a interpretação mora no modelo
# (`gz.clinica.whatsapp.message._gz_processar_resposta`) — a rota da Meta
# (`WlMetaWebhookClinica`, abaixo) usa a mesma. Antes a Meta só tratava
# opt-out e o botão "Confirmo" nunca chegava à consulta.

import logging

from odoo.http import request

from odoo.addons.whatsapp_mkt.controllers.wl_meta_webhook import WlMetaWebhookController
from odoo.addons.whatsapp_mkt.controllers.wl_webhook import WlWebhookController

# Reexportado: quem importava daqui continua achando.
from ..models.gz_whatsapp_message import CONFIRM_PATTERNS  # noqa: F401

_logger = logging.getLogger(__name__)


class WlWebhookClinica(WlWebhookController):
    """Estende o webhook do Whats MKT para interceptar respostas de
    confirmação de consulta antes do processamento padrão."""

    def _handle_direct_message(self, data):
        """Override: tenta processar como confirmação clínica primeiro.
        Se não for uma resposta de confirmação, delega ao comportamento
        original (opt-out, criação de lead CRM, etc.)."""
        message = data.get("message", {})
        key = data.get("key", {})

        if key.get("fromMe"):
            return super()._handle_direct_message(data)

        # Pacote 0811p (WPP-1): o celular pela função do núcleo — com o LID (`xxxx@lid`) o celular
        # vem em `senderPn`/`remoteJidAlt`; os dígitos do LID não são telefone.
        sender_phone = self._evo_remetente(data)
        if not sender_phone:
            return super()._handle_direct_message(data)

        # Extrair texto — suporta texto simples, extended text e button reply
        text = ""
        button_id = ""

        # Resposta de botão (formato `buttonsResponseMessage`)
        button_reply = message.get("buttonsResponseMessage", {})
        if button_reply:
            button_id = button_reply.get("selectedButtonId", "")
            text = button_reply.get("selectedDisplayText", "")

        # Resposta de botão interativo (Evolution API format)
        if not button_id:
            interactive = message.get("interactiveResponseMessage", {})
            if interactive:
                native_flow = interactive.get("nativeFlowResponseMessage", {})
                button_id = native_flow.get("name", "") or interactive.get("selectedButtonId", "")

        # Texto simples
        if not text:
            text = (
                message.get("conversation")
                or message.get("extendedTextMessage", {}).get("text")
                or ""
            ).strip()

        if not text and not button_id:
            return super()._handle_direct_message(data)

        # Tenta processar como confirmação clínica
        if self._try_process_confirmation(sender_phone, text, button_id):
            # Touch inbound para janela de 24h
            request.env["wl.lead"].sudo().touch_inbound(sender_phone)
            return

        # Não era confirmação → delega ao handler original
        return super()._handle_direct_message(data)

    def _try_process_confirmation(self, phone, text, button_id):
        """True se era a resposta à pergunta da consulta e foi gravada (ver
        `gz.clinica.whatsapp.message._gz_processar_resposta`)."""
        return request.env["gz.clinica.whatsapp.message"].sudo()._gz_processar_resposta(
            phone, text, button_id)


class WlMetaWebhookClinica(WlMetaWebhookController):
    """A rota da Meta: o botão "Confirmo"/"Remarcar" (`button_reply.id`) chega à consulta pela
    mesma interpretação do Evolution (BUG-01)."""

    def _tratar_resposta(self, env, telefone, texto, botao_id):
        if env["gz.clinica.whatsapp.message"].sudo()._gz_processar_resposta(
                telefone, texto, botao_id):
            return True
        return super()._tratar_resposta(env, telefone, texto, botao_id)
