# -*- coding: utf-8 -*-
"""Transferência entre estabelecimentos: as duas pernas andam juntas.

C27 (09/10/2026). A transferência de grupo cria DOIS lançamentos, um em
cada empresa, ligados só pela referência. Estornar ou cancelar a perna
de uma empresa deixava a da outra postada: o dinheiro "saía" de uma e
continuava "entrando" na outra, e a conta de trânsito ficava com saldo
para sempre.

Agora cada perna aponta para a outra (`gz_transferencia_par_id`) e
estorno, cancelamento e volta a rascunho valem para as duas.
"""
from odoo import _, fields, models
from odoo.exceptions import UserError

PROPAGANDO = "gz_transferencia_propagando"


class AccountMoveTransferencia(models.Model):
    _inherit = "account.move"

    gz_transferencia_par_id = fields.Many2one(
        "account.move", string="Outra perna da transferência",
        readonly=True, copy=False, index="btree_not_null",
        help="O lançamento da mesma transferência na outra empresa do "
             "grupo. Estorno e cancelamento valem para os dois.")

    def _gz_pares_fora(self):
        """As outras pernas que ainda não estão neste conjunto."""
        if self.env.context.get(PROPAGANDO):
            return self.browse()
        return self.mapped("gz_transferencia_par_id").sudo() - self

    @staticmethod
    def _gz_casado_com_extrato(mov):
        """A perna já foi casada com uma linha de extrato?"""
        return bool(mov.statement_line_id) or any(
            (l.matched_debit_ids | l.matched_credit_ids).filtered(
                lambda p: (p.debit_move_id | p.credit_move_id).move_id
                .statement_line_id)
            for l in mov.line_ids)

    def _gz_recusar_casados(self, pares, acao):
        casados = pares.filtered(lambda m: self._gz_casado_com_extrato(m))
        if casados:
            raise UserError(_(
                "Não é possível %(acao)s: a outra perna da transferência "
                "(%(mov)s, em %(emp)s) já está conciliada com o extrato. "
                "Desfaça a conciliação dela primeiro — senão uma empresa "
                "fica com a transferência e a outra sem.") % {
                    "acao": acao, "mov": ", ".join(casados.mapped("name")),
                    "emp": ", ".join(casados.mapped("company_id.name"))})

    def _reverse_moves(self, default_values_list=None, cancel=False):
        estornos = super()._reverse_moves(
            default_values_list=default_values_list, cancel=cancel)
        pares = self._gz_pares_fora().filtered(
            lambda m: m.state == "posted" and not m.reversal_move_ids)
        if pares:
            self._gz_recusar_casados(pares, _("estornar"))
            # Mesma data do estorno pedido: as duas empresas desfazem no
            # mesmo dia, e a conta de trânsito zera no mesmo período.
            data = (default_values_list or [{}])[0].get("date") \
                if default_values_list else False
            valores = [{"date": data, "ref": _("Estorno de: %s") % m.name}
                       if data else {"ref": _("Estorno de: %s") % m.name}
                       for m in pares]
            par_estornos = pares.with_context(**{PROPAGANDO: True}).with_company(
                pares[:1].company_id)._reverse_moves(
                    default_values_list=valores, cancel=True)
            for estorno, par_estorno in zip(estornos, par_estornos):
                estorno.sudo().gz_transferencia_par_id = par_estorno
                par_estorno.sudo().gz_transferencia_par_id = estorno
        return estornos

    def button_cancel(self):
        pares = self._gz_pares_fora().filtered(
            lambda m: m.state in ("draft", "posted"))
        if pares:
            self._gz_recusar_casados(pares, _("cancelar"))
        resultado = super().button_cancel()
        if pares:
            pares.with_context(**{PROPAGANDO: True}).button_cancel()
        return resultado

    def button_draft(self):
        pares = self._gz_pares_fora().filtered(lambda m: m.state == "posted")
        if pares:
            self._gz_recusar_casados(pares, _("voltar a rascunho"))
        resultado = super().button_draft()
        if pares:
            pares.with_context(**{PROPAGANDO: True}).button_draft()
        return resultado
