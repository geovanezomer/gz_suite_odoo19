# -*- coding: utf-8 -*-
"""Wizard para cancelamento de NFS-e."""
import logging
import time

from odoo import _, fields, models
from markupsafe import Markup
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class FiscalCancelWizard(models.TransientModel):
    _name = "l10n_br.fiscal.cancel.wizard"
    _description = "Cancelamento de NFS-e"

    move_id = fields.Many2one(
        "account.move", string="Fatura", required=True, readonly=True,
    )
    justificativa = fields.Text(
        string="Justificativa",
        required=True,
        help="Motivo do cancelamento (obrigatório em alguns municípios).",
    )
    destino_fatura = fields.Selection(
        [
            ("reverter", "Reverter a fatura (nota de crédito)"),
            ("reemitir", "Manter a fatura para corrigir e reemitir"),
        ],
        string="E a fatura?",
        required=True,
        default="reverter",
        help="Cancelar a nota resolve o lado fiscal; este campo resolve o "
             "contábil. Sem essa decisão a fatura ficava lançada, em "
             "aberto e sendo cobrada pela régua — de um serviço cujo "
             "documento fiscal não existe mais.\n\n"
             "• Reverter: o valor estava errado ou o serviço não ocorreu. "
             "Gera a nota de crédito e encerra a fatura. É o caso mais "
             "comum, por isso é o padrão.\n"
             "• Reemitir: a fatura está certa e o problema era outro "
             "(dado cadastral, código de serviço). A fatura fica, a "
             "cobrança fica suspensa até a nova nota sair.",
    )

    def action_confirm_cancel(self):
        """Executa o cancelamento da NFS-e via API Focus NFe."""
        self.ensure_one()
        move = self.move_id
        # Uma tela de cada vez (02/10/2026): trava ANTES de chamar a Focus —
        # o webhook do "cancelado" vê a fatura em uso e não mexe nela.
        move._gz_travar_fiscal()
        move.invalidate_recordset(["l10n_br_fiscal_state"])

        if move.l10n_br_fiscal_state == "cancelled":
            # Repetição INOFENSIVA: antes, a repetição depois de um conflito
            # dizia "só notas autorizadas" sobre uma nota já cancelada.
            move._gz_avisar_na_tela(
                _("NFS-e cancelada"),
                _("A NFS-e nº %s já está cancelada na prefeitura.") % (
                    move.l10n_br_fiscal_number or "—"), "info")
            return self._gz_encaminhar_fatura(move)
        if move.l10n_br_fiscal_state != "authorized":
            raise UserError(_("Só é possível cancelar notas autorizadas."))
        if not move.l10n_br_fiscal_ref and move.l10n_br_fiscal_ref_seq:
            # A reserva É a referência da emissão (02/10/2026: a NFS-e 39 da
            # ICARÁ ficou autorizada sem a referência principal).
            move.sudo().l10n_br_fiscal_ref = move.l10n_br_fiscal_ref_seq
        if not move.l10n_br_fiscal_ref:
            raise UserError(_("Referência fiscal não encontrada."))
        if not self.justificativa or len(self.justificativa.strip()) < 15:
            raise UserError(
                _("A justificativa deve ter pelo menos 15 caracteres.")
            )

        client = move.company_id._get_fiscal_api_client()

        try:
            result = client.cancel_nfse(
                move.l10n_br_fiscal_ref,
                justificativa=self.justificativa.strip(),
            )
            status = result.get("status", "")
            # O cancelamento de NFS-e na Focus é ASSÍNCRONO (02/10/2026): a
            # resposta pode ser "cancelado", "erro_cancelamento" (a prefeitura
            # recusou; a nota CONTINUA autorizada) ou ainda em processamento.
            # Antes, tudo que não fosse "cancelado" virava "Resposta
            # inesperada da API" — inclusive o cancelamento que ia dar certo.
            tentativas = 0
            while status not in ("cancelado", "erro_cancelamento") and tentativas < 5:
                tentativas += 1
                time.sleep(2)
                result = client.consult_nfse(move.l10n_br_fiscal_ref) or {}
                status = result.get("status", "")

            if status == "erro_cancelamento":
                raise UserError(_(
                    "A prefeitura recusou o cancelamento da NFS-e nº %(n)s — a nota CONTINUA "
                    "autorizada.\n\nMotivo informado: %(m)s\n\nSe o prazo de cancelamento "
                    "acabou, a saída é emitir uma nota de substituição.") % {
                    "n": move.l10n_br_fiscal_number or "—",
                    "m": self._gz_mensagens_focus(result) or _("(a prefeitura não detalhou)")})
            if status != "cancelado":
                move.message_post(body=Markup(_(
                    "⏳ Cancelamento da NFS-e <b>%(n)s</b> solicitado e em processamento na "
                    "prefeitura.<br/>Motivo: %(m)s<br/>O resultado aparece aqui em instantes.")) % {
                    "n": move.l10n_br_fiscal_number or "—", "m": self.justificativa})
                move._gz_avisar_na_tela(
                    _("Cancelamento solicitado"),
                    _("A prefeitura está processando o cancelamento da NFS-e nº %s.") % (
                        move.l10n_br_fiscal_number or "—"), "info")
                return {"type": "ir.actions.act_window_close"}

            if status == "cancelado":
                move.write({"l10n_br_fiscal_state": "cancelled"})
                move.message_post(
                    # \n vira quebra só no caminho de texto puro; como
                    # o corpo é Markup, a quebra tem de ser <br/>.
                    body=Markup(_(
                        "🚫 NFS-e <b>%(numero)s</b> cancelada.<br/>"
                        "Motivo: %(motivo)s"
                    )) % {"numero": move.l10n_br_fiscal_number or "—",
                          "motivo": self.justificativa},
                )
                move._gz_avisar_na_tela(
                    _("NFS-e cancelada"),
                    _("NFS-e nº %(n)s de %(f)s cancelada na prefeitura.") % {
                        "n": move.l10n_br_fiscal_number or "—", "f": move.name})
                return self._gz_encaminhar_fatura(move)
            else:
                raise UserError(
                    _("Resposta inesperada da API: status '%s'") % status
                )

        except UserError:
            raise
        except Exception as e:
            _logger.exception(
                "Erro ao cancelar NFS-e ref=%s", move.l10n_br_fiscal_ref,
            )
            raise UserError(
                _("Erro ao cancelar NFS-e: %s") % str(e)
            )

        return {"type": "ir.actions.act_window_close"}

    @staticmethod
    def _gz_mensagens_focus(dados):
        """As mensagens da prefeitura numa resposta da Focus, em texto."""
        dados = dados or {}
        erros = dados.get("erros")
        if isinstance(erros, list) and erros:
            return "; ".join((e.get("mensagem") if isinstance(e, dict) else str(e)) or ""
                             for e in erros)
        return dados.get("mensagem_sefaz") or dados.get("mensagem") or ""

    # ------------------------------------------------------------------
    # Pós-cancelamento: o destino da fatura
    # ------------------------------------------------------------------
    def _gz_encaminhar_fatura(self, move):
        """Conduz a fatura ao destino escolhido.

        Antes desta etapa o wizard cancelava a nota e parava. A fatura
        continuava lançada, em aberto e na régua de cobrança — cobrando
        o cliente por um serviço cujo documento fiscal foi cancelado.
        O fluxo contábil dependia de alguém lembrar.
        """
        self.ensure_one()
        if self.destino_fatura == "reverter":
            return self._gz_reverter(move)
        return self._gz_preparar_reemissao(move)

    def _gz_reverter(self, move):
        """Nota de crédito pelo wizard nativo, em rascunho.

        Quem cancelou a NFS-e revisa e lança — o sistema não consuma
        sozinho um lançamento que ninguém releu. A justificativa do
        cancelamento vira o motivo do estorno.

        A decisão de 29/08 (chamar `_reverse_moves` direto) foi
        revertida em 06/09: o método cru ignora `invoice_date` e não
        herda o tipo de documento exigido por
        `_check_l10n_latam_documents`. Detalhe em
        `account.move._gz_estornar_via_wizard`.
        """
        reversao = move._gz_estornar_via_wizard(
            motivo=_("NFS-e %(numero)s cancelada: %(motivo)s",
                     numero=move.l10n_br_fiscal_number or "—",
                     motivo=self.justificativa[:120]),
            lancar=False)
        move.message_post(body=_(
            "Estorno %s criado em rascunho. Revise e lance para encerrar "
            "esta fatura.", reversao.display_name))
        return {
            "type": "ir.actions.act_window",
            "name": _("Estorno da fatura"),
            "res_model": "account.move",
            "res_id": reversao.id,
            "view_mode": "form",
        }

    def _gz_preparar_reemissao(self, move):
        """Deixa a fatura pronta para a nova emissão, sem cobrar no meio.

        A suspensão da régua usa o mecanismo que o gz_cobranca_br já
        oferece (gz_cobranca_bloqueada) — se o módulo não estiver
        instalado, os campos não existem e seguimos sem suspender, só
        com o registro no chatter. hasattr em vez de depends: cancelar
        nota não pode exigir o módulo de cobrança instalado.
        """
        if hasattr(move, "gz_cobranca_bloqueada"):
            move.write({
                "gz_cobranca_bloqueada": True,
                "gz_cobranca_motivo": _(
                    "NFS-e cancelada em %(data)s — aguardando reemissão",
                    data=fields.Date.context_today(self)),
            })
            aviso_cobranca = _(" A cobrança desta fatura foi suspensa e "
                               "deve ser reativada após a nova emissão.")
        else:
            aviso_cobranca = ""
        move.message_post(body=_(
            "Fatura mantida para reemissão da NFS-e.%s Corrija o que "
            "motivou o cancelamento e use \"Emitir NFS-e\" novamente.",
            aviso_cobranca))
        return {"type": "ir.actions.act_window_close"}
