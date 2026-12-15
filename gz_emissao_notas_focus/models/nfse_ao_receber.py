# -*- coding: utf-8 -*-
"""NFS-e emitida quando a fatura é paga (23/09/2026) — opção por empresa.

A nota era emitida à mão ou agendada, e podia ser esquecida; a auditoria
"receita sem NFS-e" do MCP só achava depois. Com a opção ligada, pagar a
fatura basta.

**Por que o pagamento só MARCA, e uma rotina emite depois.** A emissão
fala com a prefeitura. Dentro da transação do pagamento, se o pagamento
fosse desfeito depois (erro, conflito), a nota já teria saído SEM
pagamento — a mesma família do defeito da nota gravada na fatura errada.
A rotina de 5 minutos só vê pagamento já gravado, e usa o caminho único
`gz_emitir_nota`.

Só fatura de cliente, lançada, sem nota ainda (`not_sent` ou vazio):
nunca por cima de nota pendente ou autorizada — o balcão, que já emite
na hora, não gera emissão dupla.
"""
import logging

from markupsafe import Markup

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

SEM_NOTA = (False, "not_sent")
#: FIN-8: a fatura ainda está paga (o "em pagamento" do Odoo 19 é pago aguardando o extrato)
PAGA = ("paid", "in_payment")


class ResCompanyNfseAoReceber(models.Model):
    _inherit = "res.company"

    gz_nfse_ao_receber = fields.Boolean(
        string="Emitir NFS-e ao receber",
        help="Quando a fatura de cliente fica paga, a NFS-e é emitida "
             "automaticamente em até 5 minutos. Desligado, a emissão "
             "continua manual.")


class AccountMoveNfseAoReceber(models.Model):
    _inherit = "account.move"

    gz_nfse_automatica_pendente = fields.Boolean(
        copy=False, index=True,
        help="Paga com a emissão automática ligada: a rotina emite a "
             "NFS-e em até 5 minutos.")

    def _invoice_paid_hook(self):
        resultado = super()._invoice_paid_hook()
        marcar = self.filtered(
            lambda m: m.move_type == "out_invoice"
            and m.company_id.gz_nfse_ao_receber
            and m.l10n_br_fiscal_state in SEM_NOTA)
        if marcar:
            marcar.sudo().write({"gz_nfse_automatica_pendente": True})
        return resultado

    @api.model
    def _cron_gz_nfse_ao_receber(self, limite=50):
        faturas = self.sudo().search([
            ("gz_nfse_automatica_pendente", "=", True),
            ("state", "=", "posted"),
        ], limit=limite, order="id asc")
        emitidas = 0
        for fatura in faturas:
            try:
                with self.env.cr.savepoint():
                    # FIN-8 (avaliação de 11/11/2026): a marca é do momento em que a fatura ficou
                    # paga. Pagamento desfeito nos 5 minutos não apagava a marca, e saía nota de
                    # atendimento sem recebimento (vira cancelamento fiscal). Reconfere aqui; se
                    # não está mais paga, só tira a marca — pagando de novo, marca de novo.
                    if (fatura.l10n_br_fiscal_state in SEM_NOTA
                            and fatura.payment_state in PAGA):
                        fatura.gz_emitir_nota()
                        emitidas += 1
                    fatura.gz_nfse_automatica_pendente = False
            except Exception as exc:  # noqa: BLE001 — uma não derruba as demais
                _logger.exception("NFS-e automática falhou na fatura %s",
                                  fatura.id)
                fatura.gz_nfse_automatica_pendente = False
                fatura.message_post(body=Markup(_(
                    "<b>NFS-e automática não foi emitida:</b> %s<br/>"
                    "Emita pela fatura depois de corrigir.")) % str(exc),
                    subtype_xmlid="mail.mt_note")
        return emitidas
