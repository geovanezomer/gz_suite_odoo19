# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

import logging

from odoo import fields, models

from .wl_provider import WlProviderError

_logger = logging.getLogger(__name__)


class WlCampaignRecipient(models.Model):
    """Um destinatário de uma campanha e o resultado do envio a ele.
    Equivalente ao 'mailing.trace' do Email Marketing nativo."""

    _name = "wl.campaign.recipient"
    _description = "Destinatário de Campanha WhatsApp"
    _order = "id desc"

    campaign_id = fields.Many2one(
        "wl.campaign", string="Campanha", required=True, ondelete="cascade", index=True,
    )
    partner_id = fields.Many2one("res.partner", string="Contato")
    group_id = fields.Many2one("wl.group", string="Grupo")
    phone = fields.Char(string="Telefone/ID WhatsApp", index=True)

    state = fields.Selection(
        selection=[
            ("pending", "Pendente"),
            ("sent", "Enviado"),
            ("delivered", "Entregue"),
            ("read", "Lido"),
            ("failed", "Falhou"),
            # FW1: a campanha chegou com o WhatsApp em modo restrito — encerrado, não sai depois
            ("restrito", "Não enviado (modo restrito)"),
        ],
        string="Situação", default="pending", index=True,
    )
    provider_message_id = fields.Char(string="ID da mensagem no provedor", index=True)
    error_message = fields.Char(string="Erro")
    sent_date = fields.Datetime(string="Enviado em")
    retry_count = fields.Integer(string="Tentativas", default=0)

    # Evita duplicidade de envio: mesmo telefone ou mesmo grupo não pode
    # aparecer duas vezes na mesma campanha (NULL não conflita — cada
    # linha de grupo tem phone=NULL, cada linha de telefone tem
    # group_id=NULL, então as duas constraints não colidem entre si).
    _phone_unique_per_campaign = models.Constraint(
        "unique(campaign_id, phone)",
        "Este telefone já é destinatário desta campanha.",
    )
    _group_unique_per_campaign = models.Constraint(
        "unique(campaign_id, group_id)",
        "Este grupo já é destinatário desta campanha.",
    )

    def _target_number(self):
        """Número/ID de destino: telefone do contato ou ID do grupo WhatsApp."""
        self.ensure_one()
        if self.group_id:
            return self.group_id.whatsapp_group_id
        return self.phone

    # ── Variáveis da mensagem (27/09/2026) ────────────────────────────
    # A ajuda da campanha prometia {nome} e {telefone}, mas NENHUM código
    # fazia a troca: a mensagem chegava com "{nome}" literal. Agora troca,
    # e outros módulos acrescentam variáveis por `_wl_variaveis` sem mexer
    # aqui (o autoatendimento põe {link_dependentes}, {convenio}...).
    def _wl_variaveis(self, texto):
        """{variavel: valor} para este destinatário. `texto` é a mensagem:
        quem estende só calcula o que ela usa (gerar link custa)."""
        self.ensure_one()
        nome = (self.partner_id.name or "").strip()
        return {"nome": nome.split()[0].title() if nome else "",
                "nome_completo": nome, "telefone": self.phone or ""}

    def _wl_personalizar(self, texto):
        """Troca {variavel} pelo valor. Variável desconhecida fica como
        está, e um erro ao calcular nunca derruba o envio."""
        self.ensure_one()
        if not texto or "{" not in texto:
            return texto
        try:
            valores = self._wl_variaveis(texto)
        except Exception:  # noqa: BLE001 — sem variável, mas a mensagem sai
            _logger.exception("Whats MKT: variáveis do destinatário %s falharam", self.id)
            return texto
        for chave, valor in valores.items():
            texto = texto.replace("{%s}" % chave, str(valor if valor is not None else ""))
        return texto

    def _send(self, provider, body, attachment_ids, template=None):
        """Envia a mensagem (texto + anexos, se houver) a este destinatário
        usando o provedor já instanciado. Atualiza o próprio estado com o
        resultado. Nunca propaga exceção — erros ficam registrados no
        registro, para não interromper o restante do disparo em massa.

        `template`: registro wl.message.template opcional. Se a Meta
        Cloud API estiver em uso, não houver anexo, e o destinatário
        estiver FORA da janela de 24h, manda como template aprovado em
        vez de texto livre (a Meta rejeita texto livre fora da janela).
        """
        self.ensure_one()
        to = self._target_number()
        if not to:
            self.write({
                "state": "failed",
                "error_message": "Destinatário sem telefone/ID de grupo definido.",
            })
            return

        try:
            result = {}
            use_template = (
                template
                and template.is_meta_approved
                and template.meta_template_name
                and not attachment_ids
                and hasattr(provider, "send_template")
                and self.phone
                and not self.env["wl.lead"].is_within_24h_window(self.phone)
            )
            if use_template:
                result = provider.send_template(
                    to, template.meta_template_name,
                    language=template.meta_template_language or "pt_BR",
                )
            # Anexos primeiro (cada um em uma mensagem própria, como o
            # WhatsApp nativo faz), o texto principal por último — assim
            # a legenda do último anexo pode carregar a mensagem também
            # quando só há 1 anexo (comportamento mais natural).
            elif attachment_ids and len(attachment_ids) == 1:
                result = provider.send_media(to, attachment_ids[0], caption=body)
            else:
                for attachment in attachment_ids:
                    provider.send_media(to, attachment)
                if body:
                    result = provider.send_text(to, body)

            self.write({
                "state": "sent",
                "provider_message_id": result.get("provider_message_id", ""),
                "sent_date": fields.Datetime.now(),
                "error_message": False,
            })
        except WlProviderError as exc:
            self._register_failure(to, exc)
        except Exception as exc:  # noqa: BLE001 — nunca deve travar o lote inteiro
            self._register_failure(to, exc)

    def _register_failure(self, to, exc):
        """Registra uma falha de envio. Se ainda houver tentativas
        disponíveis (configurável em Configurações), volta o
        destinatário para 'pending' — o próximo lote tenta de novo.
        Só marca 'failed' definitivamente após esgotar as tentativas."""
        self.ensure_one()
        max_retries = int(
            self.env["ir.config_parameter"].sudo().get_param("wl.max_retries", 2)
        )
        next_retry = self.retry_count + 1

        if next_retry <= max_retries:
            _logger.warning(
                "Whats MKT: falha ao enviar para %s (tentativa %s/%s) — "
                "voltando para a fila: %s", to, next_retry, max_retries, str(exc),
            )
            self.write({
                "state": "pending",
                "retry_count": next_retry,
                "error_message": str(exc),
            })
        else:
            _logger.error(
                "Whats MKT: falha definitiva ao enviar para %s após %s "
                "tentativa(s): %s", to, next_retry, str(exc),
            )
            self.write({
                "state": "failed",
                "retry_count": next_retry,
                "error_message": str(exc),
            })
