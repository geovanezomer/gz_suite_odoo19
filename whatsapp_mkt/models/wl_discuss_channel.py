# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

import logging
import re

from odoo import models

from .wl_provider import WlProviderError, get_provider

_logger = logging.getLogger(__name__)


class WlDiscussChannel(models.Model):
    """Extensão do canal do Discuss para espelhar mensagens ao WhatsApp.

    Quando um usuário do Odoo digita (ou anexa um arquivo) no canal espelho
    de um grupo WhatsApp, a mensagem/anexo é automaticamente repassada ao
    grupo via o provedor configurado (Evolution ou Meta).

    O flag de contexto `wl_from_whatsapp=True` é usado pelo webhook para
    evitar que mensagens vindas do WhatsApp sejam re-enviadas (loop infinito).
    """

    _inherit = "discuss.channel"

    def message_post(self, **kwargs):
        msg = super().message_post(**kwargs)

        # Conferência (onda a4): o `super()` é que cria a mensagem, e o
        # Odoo só a cria para quem pode postar NESTE canal (`mail.message`
        # confere o canal; `_mail_post_access = 'read'`). Quem não pode
        # postar recebe AccessError antes do `sudo` abaixo — que só acha o
        # grupo espelhado deste canal. Teste: test_rpc_privado.py.

        # Mensagem veio DO WhatsApp (webhook) — não reenviar, evita loop.
        if self.env.context.get("wl_from_whatsapp"):
            return msg

        wl_group = self.env["wl.group"].sudo().search(
            [("discuss_channel_id", "=", self.id)], limit=1
        )
        if not wl_group or not wl_group.whatsapp_group_id:
            return msg

        # Ignora mensagens de sistema (tracking, log de estado, etc.) —
        # só repassa comentários e e-mails de verdade.
        if kwargs.get("message_type", "comment") not in ("comment", "email"):
            return msg

        text = self._wl_extract_plain_text(kwargs.get("body", ""))
        attachments = msg.attachment_ids

        # Antes: mensagem sem texto (só anexo) era simplesmente ignorada.
        # Agora: se não há texto NEM anexo, não há nada a enviar; caso
        # contrário, sempre tenta enviar o que existir.
        if not text and not attachments:
            return msg

        try:
            # FW1: a pessoa da equipe escreveu no canal espelho e apertou Enviar — envio MANUAL.
            # Só ela: o superusuário/OdooBot (mensagens geradas por código) e as rotinas não
            # contam como clique e, no modo restrito, não chegam ao WhatsApp.
            usuario = self.env.user
            humano = (not self.env.su and not self.env.context.get("cron_id")
                      and usuario._is_internal()
                      and usuario != self.env.ref("base.user_root", raise_if_not_found=False))
            provider = get_provider(self.env, liberado=humano)
            to = wl_group.whatsapp_group_id

            if attachments:
                # Um anexo só: manda com a legenda embutida (mais natural).
                # Vários anexos: cada um em sua mensagem, texto por último.
                if len(attachments) == 1:
                    provider.send_media(to, attachments[0], caption=text)
                else:
                    for attachment in attachments:
                        provider.send_media(to, attachment)
                    if text:
                        provider.send_text(to, text)
            else:
                provider.send_text(to, text)

            _logger.info(
                "Whats MKT: mensagem repassada ao grupo '%s' (%s).",
                wl_group.name, wl_group.whatsapp_group_id,
            )
        except WlProviderError as exc:
            _logger.warning("Whats MKT: falha ao repassar ao WhatsApp: %s", str(exc))
        except Exception as exc:  # noqa: BLE001 — não deve derrubar o Discuss
            _logger.error("Whats MKT: erro ao repassar ao WhatsApp: %s", str(exc))

        return msg

    @staticmethod
    def _wl_extract_plain_text(body):
        """Converte o corpo HTML da mensagem do Discuss em texto simples."""
        text = str(body) if hasattr(body, "__html__") else (body or "")
        return re.sub(r"<[^>]+>", "", text).strip()
