# -*- coding: utf-8 -*-
import json
import logging
import secrets

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from . import const  # noqa: F401
from .asaas_client import AsaasClient

_logger = logging.getLogger(__name__)


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    code = fields.Selection(
        selection_add=[("asaas_novo", "Asaas Novo")],
        ondelete={"asaas_novo": "set default"},
    )
    asaas_api_key = fields.Char(
        string="Chave de API Asaas",
        help="Token gerado em Configurações > Integrações no painel Asaas.",
        groups="base.group_system",
    )
    asaas_environment = fields.Selection(
        selection=[("sandbox", "Sandbox (Homologação)"), ("production", "Produção")],
        default="sandbox",
        string="Ambiente Asaas",
    )
    asaas_webhook_token = fields.Char(
        string="Token do Webhook",
        help="Token compartilhado validado em cada chamada de webhook (cabeçalho asaas-access-token).",
        groups="base.group_system",
    )
    asaas_default_billing_type = fields.Selection(
        selection=[
            ("UNDEFINED", "Cliente escolhe (UNDEFINED)"),
            ("BOLETO", "Boleto"),
            ("PIX", "PIX"),
            ("CREDIT_CARD", "Cartão de Crédito"),
        ],
        default="UNDEFINED",
        string="Forma de pagamento padrão",
    )
    asaas_max_installments = fields.Integer(
        string="Máx. Parcelas",
        default=12,
        help="Número máximo de parcelas oferecido em cobranças no cartão.",
    )

    # ------------------------------------------------------------------
    # Notas Fiscais — configuração fiscal da conta
    # ------------------------------------------------------------------
    asaas_fiscal_email = fields.Char(
        string="E-mail para notificações fiscais",
        help="Usado pela Asaas para alertas relacionados às notas fiscais.",
    )
    asaas_municipal_inscription = fields.Char(string="Inscrição Municipal")
    asaas_simples_nacional = fields.Boolean(string="Optante pelo Simples Nacional", default=True)
    asaas_cultural_projects_promoter = fields.Boolean(string="Incentivador Cultural")
    asaas_cnae = fields.Char(string="CNAE")
    asaas_rps_serie = fields.Char(string="Série do RPS")
    asaas_rps_number = fields.Integer(string="Próximo número de RPS")
    asaas_lote_number = fields.Integer(string="Próximo número de lote")
    asaas_special_tax_regime = fields.Char(
        string="Regime Especial de Tributação",
        help="Só necessário se 'usesSpecialTaxRegimes' vier true na consulta "
             "de exigências municipais.",
    )
    asaas_service_list_item = fields.Char(
        string="Item da Lista de Serviço",
        help="Só necessário se 'usesServiceListItem' vier true na consulta "
             "de exigências municipais.",
    )
    asaas_nbs_code = fields.Char(string="Código NBS")
    # Autenticação com o portal da prefeitura — qual campo é exigido
    # depende do 'authenticationType' retornado na consulta municipal.
    asaas_municipal_username = fields.Char(string="Usuário do portal da prefeitura")
    asaas_municipal_password = fields.Char(string="Senha do portal da prefeitura")
    asaas_municipal_access_token = fields.Char(string="Token de acesso da prefeitura")
    asaas_municipal_certificate = fields.Binary(string="Certificado digital (.pfx)")
    asaas_municipal_certificate_filename = fields.Char(string="Nome do arquivo do certificado")
    asaas_municipal_certificate_password = fields.Char(string="Senha do certificado digital")
    asaas_fiscal_info_synced = fields.Boolean(
        string="Configuração fiscal enviada à Asaas", readonly=True,
    )

    def action_asaas_check_municipal_options(self):
        """Primeiro passo recomendado pela própria Asaas: consulta o que
        a prefeitura do município da conta exige ANTES de configurar —
        evita enviar campos errados ou faltando."""
        self.ensure_one()
        client = self._get_asaas_client()
        data = client.list_municipal_options()
        auth_type = data.get("authenticationType") or _("não informado")
        needs_regime = _("Sim") if data.get("usesSpecialTaxRegimes") else _("Não")
        needs_service_item = _("Sim") if data.get("usesServiceListItem") else _("Não")
        supports_cancel = _("Sim") if data.get("supportsCancellation") else _("Não")
        message = _(
            "Autenticação exigida: %(auth)s | Exige Regime Especial: %(regime)s | "
            "Exige Item de Lista de Serviço: %(item)s | Permite cancelamento: %(cancel)s"
        ) % {
            "auth": auth_type, "regime": needs_regime,
            "item": needs_service_item, "cancel": supports_cancel,
        }
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Exigências fiscais do seu município"),
                "message": message,
                "type": "info",
                "sticky": True,
            },
        }

    def action_asaas_save_fiscal_info(self):
        """Envia a configuração fiscal da empresa pra Asaas — precisa ser
        feito uma vez antes de conseguir emitir qualquer nota fiscal.
        Recomenda-se rodar 'Consultar Exigências do Município' antes."""
        for provider in self:
            client = provider._get_asaas_client()
            payload = {
                "email": provider.asaas_fiscal_email or self.env.user.email or "",
                "simplesNacional": provider.asaas_simples_nacional,
                "culturalProjectsPromoter": provider.asaas_cultural_projects_promoter,
            }
            if provider.asaas_municipal_inscription:
                payload["municipalInscription"] = provider.asaas_municipal_inscription
            if provider.asaas_cnae:
                payload["cnae"] = provider.asaas_cnae
            if provider.asaas_special_tax_regime:
                payload["specialTaxRegime"] = provider.asaas_special_tax_regime
            if provider.asaas_service_list_item:
                payload["serviceListItem"] = provider.asaas_service_list_item
            if provider.asaas_nbs_code:
                payload["nbsCode"] = provider.asaas_nbs_code
            if provider.asaas_rps_serie:
                payload["rpsSerie"] = provider.asaas_rps_serie
            if provider.asaas_rps_number:
                payload["rpsNumber"] = provider.asaas_rps_number
            if provider.asaas_lote_number:
                payload["loteNumber"] = provider.asaas_lote_number
            if provider.asaas_municipal_username:
                payload["username"] = provider.asaas_municipal_username
            if provider.asaas_municipal_password:
                payload["password"] = provider.asaas_municipal_password
            if provider.asaas_municipal_access_token:
                payload["accessToken"] = provider.asaas_municipal_access_token
            if provider.asaas_municipal_certificate_password:
                payload["certificatePassword"] = provider.asaas_municipal_certificate_password
            # certificateFile é enviado via multipart pela API — se
            # preenchido, é tratado à parte (não incluído no payload JSON).
            client.create_or_update_fiscal_info(payload)
            provider.asaas_fiscal_info_synced = True
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Asaas"),
                "message": _("Configuração fiscal enviada com sucesso."),
                "type": "success",
                "sticky": False,
            },
        }

    def action_asaas_check_fiscal_info(self):
        self.ensure_one()
        client = self._get_asaas_client()
        data = client.get_fiscal_info()
        message = _("Simples Nacional: %s | Município apto: %s") % (
            _("Sim") if data.get("simplesNacional") else _("Não"),
            _("Sim") if data.get("status") not in (None, "", "PENDING") else _("Pendente"),
        )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Asaas — Situação Fiscal"), "message": message, "sticky": True},
        }

    def _compute_feature_support_fields(self):
        super()._compute_feature_support_fields()
        self.filtered(lambda provider: provider.code == 'asaas_novo').update({
            'support_refund': 'partial',
        })

    # ------------------------------------------------------------------
    # Constraints (Mercado Pago Pattern)
    # ------------------------------------------------------------------
    @api.constrains('asaas_api_key', 'state')
    def _check_asaas_api_key(self):
        """Valida que a API key não está vazia quando provider está habilitado."""
        for provider in self:
            if provider.code == 'asaas_novo' and provider.state in ('enabled', 'test'):
                if not provider.asaas_api_key:
                    raise ValidationError(
                        _("A chave de API é obrigatória para habilitar o provider Asaas.")
                    )
    
    @api.constrains('asaas_webhook_token', 'state')
    def _check_asaas_webhook_token(self):
        """Valida que o webhook token não está vazio quando provider está habilitado."""
        for provider in self:
            if provider.code == 'asaas_novo' and provider.state in ('enabled', 'test'):
                if not provider.asaas_webhook_token:
                    raise ValidationError(
                        _("O token do webhook é obrigatório para habilitar o provider Asaas.")
                    )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _get_asaas_client(self):
        self.ensure_one()
        return AsaasClient(self.asaas_api_key, self.asaas_environment or "sandbox")

    @api.model
    def _get_compatible_providers(self, *args, **kwargs):
        providers = super()._get_compatible_providers(*args, **kwargs)
        currency = kwargs.get("currency_id")
        if currency:
            currency_rec = self.env["res.currency"].browse(currency)
            if currency_rec.name and currency_rec.name != "BRL":
                providers = providers.filtered(lambda p: p.code != "asaas_novo")
        return providers

    def _get_default_payment_method_codes(self):
        """Retorna os códigos de métodos de pagamento padrão para Asaas Novo."""
        if self.code != 'asaas_novo':
            return super()._get_default_payment_method_codes()
        return const.DEFAULT_PAYMENT_METHOD_CODES

    def _asaas_get_inline_form_values(self, partner_id):
        self.ensure_one()
        partner = self.env['res.partner'].browse(partner_id).exists()
        inline_form_values = {
            'email': partner.email or '',
            'phone': partner.phone or '',
            'postal_code': (partner.zip or '').replace('-', '').replace(' ', ''),
            'cpf_cnpj': (partner.vat or '').replace('.', '').replace('-', '').replace('/', ''),
            'holder_name': partner.name or '',
            'max_installments': max(self.asaas_max_installments or 1, 1),
        }
        return json.dumps(inline_form_values)

    def _get_redirect_form_view(self, is_validation=False):
        """Use the Asaas redirect template required by the generic payment flow."""
        self.ensure_one()
        if self.code != 'asaas_novo':
            return super()._get_redirect_form_view(is_validation=is_validation)
        return self.env.ref('payment_asaas_novo.asaas_novo_redirect')

    # ------------------------------------------------------------------
    # Webhook URL helper
    # ------------------------------------------------------------------
    def asaas_get_webhook_url(self):
        self.ensure_one()
        base_url = self.get_base_url()
        return f"{base_url}/payment/asaas/webhook"

    def action_asaas_generate_webhook_token(self):
        for provider in self:
            provider.asaas_webhook_token = secrets.token_urlsafe(32)
        return True

    def action_asaas_register_webhook(self):
        """Registra o endpoint de webhook na conta Asaas automaticamente."""
        for provider in self:
            if not provider.asaas_api_key:
                raise UserError(_("Configure a chave de API antes de registrar o webhook."))
            if not provider.asaas_webhook_token:
                provider.action_asaas_generate_webhook_token()
            client = provider._get_asaas_client()
            payload = {
                "name": f"Odoo - {provider.display_name}",
                "url": provider.asaas_get_webhook_url(),
                "email": self.env.user.email or "",
                "enabled": True,
                "interrupted": False,
                "apiVersion": 3,
                "authToken": provider.asaas_webhook_token,
                "events": [
                    "PAYMENT_CREATED",
                    "PAYMENT_UPDATED",
                    "PAYMENT_CONFIRMED",
                    "PAYMENT_RECEIVED",
                    "PAYMENT_OVERDUE",
                    "PAYMENT_DELETED",
                    "PAYMENT_REFUNDED",
                    "PAYMENT_CHARGEBACK_REQUESTED",
                    "SUBSCRIPTION_CREATED",
                    "SUBSCRIPTION_UPDATED",
                    "SUBSCRIPTION_DELETED",
                    "SUBSCRIPTION_INACTIVATED",
                    "INVOICE_CREATED",
                    "INVOICE_UPDATED",
                    "INVOICE_SYNCHRONIZED",
                    "INVOICE_AUTHORIZED",
                    "INVOICE_PROCESSING_CANCELLATION",
                    "INVOICE_CANCELED",
                    "INVOICE_CANCELLATION_DENIED",
                    "INVOICE_ERROR",
                ],
            }
            client.create_webhook(payload)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Asaas"),
                "message": _("Webhook registrado com sucesso."),
                "type": "success",
                "sticky": False,
            },
        }


# ============================================================================
# Module Hooks (Mercado Pago Pattern)
# ============================================================================

def post_init_hook(env):
    """
    Post-install hook para configurar o provider Asaas.
    
    Com Hosted Invoice (UNDEFINED billing type), não precisamos criar
    payment.method records separados. O Asaas gerencia a escolha do método.
    """
    _logger.info("Asaas payment module: post_init_hook executado")

    provider_model = env['payment.provider']

    # Ensure provider-specific account.payment.method exists (required by account_payment).
    if hasattr(provider_model, '_setup_provider'):
        provider_model._setup_provider('asaas_novo')

    providers = provider_model.search([('code', '=', 'asaas_novo')])
    for provider in providers:
        if hasattr(provider, '_ensure_payment_method_line'):
            if not provider.journal_id:
                provider.journal_id = env['account.journal'].search([
                    ('company_id', '=', provider.company_id.id),
                    ('type', '=', 'bank'),
                ], limit=1)
            provider._ensure_payment_method_line()


def uninstall_hook(env):
    """
    Uninstall hook para limpar configurações do Asaas.
    
    Mantido simples para evitar problemas com dados existentes.
    """
    _logger.info("Asaas payment module: uninstall_hook executado")
