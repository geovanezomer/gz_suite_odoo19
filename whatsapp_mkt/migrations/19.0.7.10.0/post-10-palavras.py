# -*- coding: utf-8 -*-
"""19.0.7.10.0 — palavras de saída e resposta automática ao opt-out (decisão do dono D4, 15/10/2026:
"separar processo de marketing"; decisao_admin §1.1 D4, §4.3 AD1W).

- `wl.opt_out_keywords` gravado: tira CANCELAR e REMOVER (em qualquer grafia: maiúscula, minúscula,
  acento, espaço), mantém as demais palavras na ordem e na grafia da casa. Se só sobravam as duas,
  o parâmetro sai e vale o padrão do código (lista vazia não descadastraria ninguém). Sem parâmetro
  gravado, nada a fazer: o padrão do código já não as tem.
- `wl.opt_out_auto_reply`: troca pelo texto novo SÓ se ainda for o padrão antigo; texto escrito
  pela casa fica. Sem parâmetro gravado, nada é gravado (vazio = sem resposta automática, como antes).

Idempotente: a 2ª execução não acha o que mudar. Nenhuma mensagem é enviada. Os valores ficam
escritos aqui (e não importados do modelo) para a migração continuar valendo se o padrão mudar.
"""
import logging
import re
import unicodedata

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

PALAVRAS = "wl.opt_out_keywords"
RESPOSTA = "wl.opt_out_auto_reply"
SAEM = {"CANCELAR", "REMOVER"}
RESPOSTA_ANTIGA = ("Você não receberá mais mensagens nossas. Para voltar a receber, entre em "
                   "contato conosco.")
RESPOSTA_NOVA = ("Você não receberá mais mensagens de divulgação. Avisos de um pedido ou "
                 "atendimento que você já começou continuam chegando.")


def _normaliza(valor):
    """A mesma normalização do webhook (`WlWebhookController._e_pedido_de_saida`)."""
    sem_acento = "".join(c for c in unicodedata.normalize("NFD", valor or "")
                         if unicodedata.category(c) != "Mn")
    return re.sub(r"[^A-Z0-9 ]+", " ", sem_acento.upper()).strip()


def _palavras(icp):
    bruto = icp.get_param(PALAVRAS)
    if not bruto:
        return
    itens = [p.strip() for p in bruto.split(",")]
    ficam = [p for p in itens if p and _normaliza(p) not in SAEM]
    tiradas = [p for p in itens if p and _normaliza(p) in SAEM]
    if not tiradas:
        return
    novo = ",".join(ficam)
    icp.set_param(PALAVRAS, novo or False)
    _logger.info("whatsapp_mkt 19.0.7.10.0: %s sem %s → %s", PALAVRAS, ", ".join(tiradas),
                 novo or "(apagado: vale o padrão do código)")


def _resposta(icp):
    atual = icp.get_param(RESPOSTA)
    if not atual or atual.strip() != RESPOSTA_ANTIGA:
        if atual and atual.strip() != RESPOSTA_NOVA:
            _logger.info("whatsapp_mkt 19.0.7.10.0: %s personalizado, mantido.", RESPOSTA)
        return
    icp.set_param(RESPOSTA, RESPOSTA_NOVA)
    _logger.info("whatsapp_mkt 19.0.7.10.0: %s trocado pelo texto novo.", RESPOSTA)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    icp = env["ir.config_parameter"].sudo()
    _palavras(icp)
    _resposta(icp)
