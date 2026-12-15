# -*- coding: utf-8 -*-
import re

from odoo import _, fields, models
from odoo.exceptions import UserError


def _only_digits(value):
    return re.sub(r"\D", "", value or "")


class ResPartner(models.Model):
    _inherit = "res.partner"

    asaas_customer_id = fields.Char(string="ID Cliente Asaas", index=True, copy=False)
    asaas_notification_disabled = fields.Boolean(
        string="Desabilitar todas as notificações Asaas",
        help="Quando marcado, este cliente nunca recebe nenhuma "
             "notificação automática da Asaas (nem cobrança criada, "
             "nem vencimento, nada) — nem por e-mail, SMS ou WhatsApp.",
    )
    asaas_notification_ids = fields.One2many(
        "payment.asaas.notification", "partner_id", string="Notificações Asaas"
    )
    asaas_notification_count = fields.Integer(compute="_compute_asaas_notification_count")

    def _compute_asaas_notification_count(self):
        for partner in self:
            partner.asaas_notification_count = len(partner.asaas_notification_ids)

    def _asaas_build_payload(self):
        self.ensure_one()
        
        # Validar campos obrigatórios
        if not self.name:
            raise UserError(_("Cliente '%s' deve ter um nome para criar cobrança no Asaas.") % self.id)
        
        # CPF/CNPJ é obrigatório (validação feita em _asaas_get_or_create_customer)
        cpf_cnpj = _only_digits(self.vat or "")
        
        return {
            "name": self.name.strip(),
            "cpfCnpj": cpf_cnpj,
            "email": self.email or "",
            "mobilePhone": _only_digits(self.phone or ""),
            "phone": _only_digits(self.phone or ""),
            "address": self.street or "",
            "addressNumber": getattr(self, "street_number", "") or "",
            "complement": self.street2 or "",
            # gz_bairro vem do gz_emissao_notas_focus, que é opcional
            # para o gateway — getattr é defesa legítima aqui. O nome
            # anterior (l10n_br_district) não existia e ia sempre vazio.
            "province": getattr(self, "gz_bairro", "") or "",
            "postalCode": _only_digits(self.zip or ""),
            "externalReference": f"odoo-partner-{self.id}",
            "notificationDisabled": self.asaas_notification_disabled,
        }

    def _asaas_provider(self):
        """O provedor Asaas, buscado UMA vez.

        Estava dentro do laço, e é o mesmo para todos os parceiros:
        sincronizar duzentos clientes fazia duzentas consultas
        idênticas a `payment.provider`. E o erro de configuração era
        levantado na primeira volta, depois de já ter processado
        parceiro nenhum — o que ao menos era consistente, mas por acaso.

        Verificar antes do laço também melhora a mensagem: quem
        selecionou duzentos contatos descobre que falta configurar o
        provedor ANTES de esperar a sincronização começar.
        """
        provider = self.env["payment.provider"].search(
            [("code", "=", "asaas_novo")], limit=1)
        if not provider:
            raise UserError(_(
                "Configure ao menos um provedor Asaas antes de "
                "sincronizar.\n\n"
                "Faturamento → Configuração → Provedores de Pagamento."))
        return provider

    def action_asaas_sync_customer(self):
        provider = self._asaas_provider()
        for partner in self:
            partner._asaas_get_or_create_customer(provider)
        return True

    def action_asaas_update_customer(self):
        """Reenvia os dados atuais do cliente pra Asaas — necessário
        depois de mudar 'Desabilitar notificações' ou outro dado, já
        que a criação inicial só acontece uma vez."""
        provider = self._asaas_provider()
        # O cliente HTTP também sai do laço: reconstruí-lo por parceiro
        # refazia a leitura de credenciais a cada volta.
        cliente = provider._get_asaas_client()
        for partner in self:
            # O código DESTA conta (29/09/2026), não o antigo do contato.
            codigo = partner._asaas_get_or_create_customer(provider)
            cliente.update_customer(codigo, partner._asaas_build_payload())
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Asaas"), "message": _("Cliente atualizado."), "type": "success"},
        }

    def action_asaas_sync_notifications(self):
        """Busca (ou atualiza) as notificações deste cliente na Asaas."""
        self.ensure_one()
        provider = self.env["payment.provider"].search([("code", "=", "asaas_novo")], limit=1)
        if not provider:
            raise UserError(_("Configure ao menos um provedor Asaas."))
        self.env["payment.asaas.notification"]._sync_for_partner(provider, self)
        return {
            "type": "ir.actions.act_window",
            "name": _("Notificações Asaas — %s") % self.name,
            "res_model": "payment.asaas.notification",
            "view_mode": "list,form",
            "domain": [("partner_id", "=", self.id)],
        }
