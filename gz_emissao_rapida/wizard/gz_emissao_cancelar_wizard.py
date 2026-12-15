# -*- coding: utf-8 -*-
"""Cancelamento de atendimento pelo backoffice.

A recepção cancela o que é do dia dela. Tudo o mais — o pedido que chega
por telefone na terça sobre o atendimento de sexta, a devolução, a
disputa — cai aqui.

Eu tinha construído a trava que empurra esses casos para o financeiro
sem construir a ferramenta que o financeiro usaria. A regra existia, o
destino dela não.

Um assistente, e não um botão direto, porque o motivo é obrigatório e
precisa de um lugar para ser digitado. E porque cancelar fora do prazo
da recepção merece uma tela que diga o que vai acontecer antes de
acontecer, em vez de um clique que desfaz lançamento sem aviso.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class GzEmissaoCancelarWizard(models.TransientModel):
    _name = "gz.emissao.cancelar.wizard"
    _description = "Cancelar atendimento da emissão rápida"

    registro_id = fields.Many2one(
        "gz.emissao.registro", string="Atendimento", required=True,
        readonly=True)
    motivo = fields.Char(string="Motivo", required=True)

    resumo = fields.Text(string="O que será feito", readonly=True,
                         compute="_compute_resumo")
    fora_do_prazo = fields.Boolean(compute="_compute_resumo")
    nota_autorizada = fields.Boolean(compute="_compute_resumo")

    @api.depends("registro_id")
    def _compute_resumo(self):
        for wiz in self:
            registro = wiz.registro_id
            pode, impedimento = (registro.gz_pode_cancelar()
                                 if registro else (False, ""))
            move = registro.move_id if registro else False
            autorizada = bool(
                move and "l10n_br_fiscal_state" in move._fields
                and move.l10n_br_fiscal_state == "authorized")

            linhas = []
            for pagamento in registro.pagamento_ids.mapped("payment_id"):
                linhas.append(_("• Pagamento %s será CANCELADO (não apagado).")
                              % (pagamento.name or pagamento.id))
            if move and autorizada:
                linhas.append(_(
                    "• Fatura %s será ESTORNADA por lançamento de "
                    "reversão.") % move.name)
                linhas.append(_(
                    "• A NFS-e nº %s continua VÁLIDA na prefeitura e "
                    "precisa ser cancelada por lá, com prazo.")
                    % (move.l10n_br_fiscal_number or "—"))
            elif move:
                linhas.append(_("• Fatura %s será CANCELADA (não apagada).")
                              % move.name)
            if not pode and impedimento:
                linhas.append(_(
                    "\nObservação: %s Como este cancelamento parte do "
                    "backoffice, a restrição de prazo não se aplica.")
                    % impedimento)

            wiz.resumo = "\n".join(linhas) or _("Nada a desfazer.")
            wiz.fora_do_prazo = not pode
            wiz.nota_autorizada = autorizada

    @api.model
    def default_get(self, campos):
        valores = super().default_get(campos)
        ativo = self.env.context.get("active_id")
        if ativo and self.env.context.get("active_model") == \
                "gz.emissao.registro":
            valores["registro_id"] = ativo
        return valores

    def action_confirmar(self):
        self.ensure_one()
        registro = self.registro_id
        if registro.cancelado:
            raise UserError(_("Este atendimento já foi cancelado."))

        # ignorar_prazo: é exatamente para isto que o backoffice existe.
        # A trava de mesmo dia protege a recepção de desfazer coisa
        # antiga sem contexto; quem está aqui tem o contexto.
        fiscal = registro.gz_cancelar(self.motivo, ignorar_prazo=True)

        if fiscal:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Atendimento cancelado"),
                    "message": _(
                        "O financeiro foi desfeito. A NFS-e nº %s "
                        "continua válida na prefeitura — solicite o "
                        "cancelamento por lá.")
                    % (registro.move_id.l10n_br_fiscal_number or "—"),
                    "type": "warning",
                    "sticky": True,
                },
            }
        return {"type": "ir.actions.act_window_close"}
