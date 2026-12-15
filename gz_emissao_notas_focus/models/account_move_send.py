# -*- coding: utf-8 -*-
"""
Override do account.move.send para integrar emissão fiscal brasileira
no fluxo nativo de "Imprimir e enviar".

Registra o Extra EDI "br_nfse" que aparece como checkbox no dialog,
e usa os hooks _call_web_service_before/after_invoice_pdf_render para
emitir e consultar a NFS-e via Focus NFe.
"""
import logging
import time

from odoo import _, api, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AccountMoveSend(models.AbstractModel):
    _inherit = "account.move.send"

    # ------------------------------------------------------------------
    # Extra EDI: registrar checkbox "NFS-e (Brasil)" no dialog
    # ------------------------------------------------------------------

    @api.model
    def _get_all_extra_edis(self):
        res = super()._get_all_extra_edis()
        res["br_nfse"] = {
            "label": _("NFS-e (Brasil)"),
            "is_applicable": self._is_br_nfse_applicable,
            "help": _("Emitir Nota Fiscal de Serviço Eletrônica na prefeitura via Focus NFe."),
        }
        return res

    @staticmethod
    def _is_br_nfse_applicable(move):
        """Determina se o checkbox NFS-e deve aparecer/ser selecionado."""
        return (
            move.company_id.country_id.code == "BR"
            and move.is_invoice(include_receipts=False)
            and move.state == "posted"
            and move.l10n_br_fiscal_state == "not_sent"
            and move.company_id.l10n_br_fiscal_api_token  # API configurada
        )

    # ------------------------------------------------------------------
    # Hook: validação antes do render do PDF
    # ------------------------------------------------------------------

    @api.model
    def _hook_invoice_document_before_pdf_report_render(self, invoice, invoice_data):
        super()._hook_invoice_document_before_pdf_report_render(invoice, invoice_data)

        if "br_nfse" not in invoice_data.get("extra_edis", {}):
            return

        errors = []

        # Dados da empresa
        company = invoice.company_id
        if not company.l10n_br_fiscal_api_token:
            errors.append(_("Token da API Focus NFe não configurado em Configurações."))
        if not company.vat:
            errors.append(_("CNPJ da empresa não configurado."))
        if not company.l10n_br_inscricao_municipal:
            errors.append(_("Inscrição Municipal da empresa não configurada."))
        if not company.l10n_br_city_ibge_code:
            errors.append(_("Código IBGE do município da empresa não configurado."))

        # Dados do cliente
        if not invoice.partner_id.vat:
            errors.append(
                _("Cliente '%s' sem CPF/CNPJ.") % invoice.partner_id.display_name
            )

        # Dados do serviço
        if not invoice.l10n_br_service_code:
            errors.append(_("Código de serviço LC 116 não informado na fatura."))

        if errors:
            invoice_data["error"] = {
                "error_title": _("Validação fiscal — NFS-e"),
                "errors": errors,
            }

    # ------------------------------------------------------------------
    # Hook: emitir NFS-e ANTES do render do PDF
    # ------------------------------------------------------------------

    @api.model
    def _call_web_service_before_invoice_pdf_render(self, invoices_data):
        super()._call_web_service_before_invoice_pdf_render(invoices_data)

        for invoice, invoice_data in invoices_data.items():
            if "br_nfse" not in invoice_data.get("extra_edis", {}):
                continue
            if invoice_data.get("error"):
                continue  # Pular se já tem erro de validação
            # Repetição INOFENSIVA (02/10/2026): se o Odoo repetir o envio
            # depois de um conflito, ou a nota já saiu, não se reemite — e
            # não é erro. Antes, a repetição dizia "já autorizada" na tela
            # sobre uma emissão que tinha dado certo.
            if invoice.l10n_br_fiscal_state in ("authorized", "pending"):
                continue

            try:
                _logger.info(
                    "FiscalEmission: emitindo NFS-e para fatura %s",
                    invoice.name,
                )
                # Delega ao caminho único em account.move.gz_emitir_nota,
                # o mesmo que a ferramenta MCP usa.
                #
                # SEM `forcar` (22/09/2026). A caixa "NFS-e" só aparece
                # para fatura `not_sent`, então `forcar` não tinha nada a
                # liberar no uso normal — só desligava as travas de "já
                # autorizada" e "em emissão" nos casos em que elas
                # importam: envio em lote processado depois, ou duas
                # pessoas enviando a mesma fatura. Nesses, forçar é
                # emitir a segunda NFS-e.
                invoice.gz_emitir_nota()

            except UserError as e:
                invoice_data["error"] = {
                    "error_title": _("Erro na emissão da NFS-e"),
                    "errors": [str(e)],
                }
            except Exception as e:
                _logger.exception(
                    "FiscalEmission: erro inesperado ao emitir NFS-e para %s",
                    invoice.name,
                )
                invoice_data["error"] = {
                    "error_title": _("Erro inesperado na emissão fiscal"),
                    "errors": [str(e)],
                    "retry": True,
                }

    # ------------------------------------------------------------------
    # Hook: consultar resultado DEPOIS do render do PDF
    # ------------------------------------------------------------------

    # Quantas vezes tenta consultar na hora (feedback quase instantâneo)
    # antes de desistir e deixar pro cron de 5 em 5 minutos.
    _FISCAL_POLL_ATTEMPTS = 5
    _FISCAL_POLL_DELAY_SECONDS = 2

    @api.model
    def _call_web_service_after_invoice_pdf_render(self, invoices_data):
        super()._call_web_service_after_invoice_pdf_render(invoices_data)

        for invoice, invoice_data in invoices_data.items():
            if "br_nfse" not in invoice_data.get("extra_edis", {}):
                continue
            if invoice_data.get("error"):
                continue
            if invoice.l10n_br_fiscal_state != "pending":
                continue
            if not invoice.l10n_br_fiscal_ref:
                continue

            try:
                client = invoice.company_id._get_fiscal_api_client()

                # Poll rápido: muitas prefeituras respondem em poucos
                # segundos. Tenta algumas vezes com espera curta antes
                # de deixar pro cron — dá feedback quase instantâneo
                # no caso comum, sem travar indefinidamente no caso lento.
                data = None
                for attempt in range(self._FISCAL_POLL_ATTEMPTS):
                    data = client.consult_nfse(invoice.l10n_br_fiscal_ref)
                    status = data.get("status", "")
                    if status != "processando_autorizacao":
                        break
                    if attempt < self._FISCAL_POLL_ATTEMPTS - 1:
                        time.sleep(self._FISCAL_POLL_DELAY_SECONDS)

                status = data.get("status", "")

                if status == "autorizado":
                    invoice._process_fiscal_authorized(client, data)
                    invoice._gz_avisar_na_tela(
                        _("NFS-e autorizada"),
                        _("NFS-e nº %(n)s de %(f)s autorizada. O PDF e o XML estão no histórico.") % {
                            "n": invoice.l10n_br_fiscal_number or "—", "f": invoice.name})

                elif status == "erro_autorizacao":
                    erros = data.get("erros", [])
                    msgs = [e.get("mensagem", str(e)) for e in erros]
                    invoice.write({"l10n_br_fiscal_state": "error"})
                    invoice_data["error"] = {
                        "error_title": _("Prefeitura rejeitou a NFS-e"),
                        "errors": msgs,
                    }

                elif status == "processando_autorizacao":
                    invoice._gz_avisar_na_tela(
                        _("NFS-e enviada"),
                        _("%s: a prefeitura ainda está processando. O resultado aparece no "
                          "histórico em alguns minutos.") % invoice.name, "info")
                    # Ainda não saiu depois das tentativas rápidas — o
                    # cron assume a partir daqui e consulta de novo em
                    # até 5 minutos, sem precisar de ação manual.
                    invoice.message_post(
                        body=_(
                            "⏳ NFS-e enviada e em processamento na prefeitura "
                            "(resposta não chegou nos primeiros segundos). "
                            "O status será atualizado automaticamente em "
                            "alguns minutos, ou clique em 'Consultar Status "
                            "Fiscal' pra tentar de novo agora."
                        ),
                    )

            except Exception as e:
                _logger.exception(
                    "FiscalEmission: erro ao consultar NFS-e ref=%s",
                    invoice.l10n_br_fiscal_ref,
                )
                # Não setar como erro — o cron vai tentar de novo
                invoice.message_post(
                    body=_(
                        "⚠️ NFS-e enviada, mas não foi possível consultar o "
                        "status agora. Será consultada automaticamente."
                    ),
                )

    # ------------------------------------------------------------------
    # Hook: incluir PDF/XML fiscal nos attachments do chatter
    # ------------------------------------------------------------------

    @api.model
    def _get_invoice_extra_attachments(self, move):
        res = super()._get_invoice_extra_attachments(move)
        if move.l10n_br_fiscal_pdf_id:
            res += move.l10n_br_fiscal_pdf_id
        if move.l10n_br_fiscal_xml_id:
            res += move.l10n_br_fiscal_xml_id
        return res
