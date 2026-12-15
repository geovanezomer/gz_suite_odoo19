# -*- coding: utf-8 -*-
"""Cobrança do plano de tratamento — OPCIONAL e nativa (23/09/2026).

O plano odontológico tinha orçamento, validade, aprovação e execução, mas
nenhuma cobrança — e não se ligava às sessões. Só funcionava cobrar
sessão a sessão; o tratamento fechado (entrada + parcelas) não tinha
caminho, e faturar o plano à mão fazia cada sessão reaparecer como "falta
faturar" — risco de cobrança em dobro.

TUDO NATIVO, por princípio da casa:

* **fatura** = `account.move` com os PRODUTOS dos procedimentos (serviço
  ou mercadoria, como no cadastro) — o mesmo objeto da fatura da consulta;
* **parcelas** = condição de pagamento nativa (`account.payment.term`):
  à vista, 30/60/90, entrada + parcelas;
* **desconto** do plano = desconto percentual nativo das linhas.

Opcional por plano: quem não fatura o plano cobra por sessão, como antes.
Ligada à linha do plano, a sessão de um plano FATURADO fica coberta pela
fatura dele e não aparece como pendente.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class PlanoTratamentoFatura(models.Model):
    _inherit = "gz.clinica.plano.tratamento"

    fatura_id = fields.Many2one(
        "account.move", string="Fatura do plano", readonly=True, copy=False,
        help="Fatura do tratamento fechado. Com ela, as sessões ligadas ao "
             "plano ficam cobertas e não são cobradas de novo.")
    condicao_pagamento_id = fields.Many2one(
        "account.payment.term", string="Condição de pagamento",
        help="Condição nativa do Odoo para as parcelas (à vista, 30/60/90, "
             "entrada + parcelas). Vazio = à vista.")

    def action_gz_faturar_plano(self):
        """Fatura nativa com os produtos do plano — no titular da família."""
        self.ensure_one()
        if not self.company_id.gz_habilitar_financeiro:
            raise UserError(_(
                "O faturamento da clínica está desligado nesta filial "
                "(Configurações da Clínica)."))
        if self.estado not in ("aprovado", "em_execucao"):
            raise UserError(_(
                "Só se fatura plano APROVADO pelo paciente."))
        if self.fatura_id and self.fatura_id.state != "cancel":
            raise UserError(_("Este plano já tem a fatura %s.")
                            % self.fatura_id.name)
        linhas = self.linha_ids.filtered(
            lambda l: l.valor_total and l.procedimento_id.product_id)
        if not linhas:
            raise UserError(_("O plano não tem procedimento com valor."))
        desconto = (self.valor_desconto / self.valor_total * 100.0) \
            if self.valor_total and self.valor_desconto else 0.0
        pagador = self.paciente_id.gz_titular_familia_id or self.paciente_id
        fatura = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": pagador.id,
            "company_id": self.company_id.id,
            "invoice_origin": self.name,
            "invoice_payment_term_id": self.condicao_pagamento_id.id or False,
            "invoice_line_ids": [(0, 0, {
                "product_id": l.procedimento_id.product_id.id,
                "name": "%s — %s" % (l.descricao, self.paciente_id.name),
                "quantity": l.quantidade or 1.0,
                "price_unit": l.valor_unitario, "discount": desconto,
            }) for l in linhas],
        })
        self.fatura_id = fatura.id
        self.message_post(body=Markup(_(
            "💳 Fatura %(f)s do plano criada em rascunho: %(v)s. As sessões "
            "ligadas a este plano ficam cobertas por ela.")) % {
            "f": fatura.name or _("(rascunho)"), "v": self.valor_final})
        return {"type": "ir.actions.act_window", "res_model": "account.move",
                "res_id": fatura.id, "view_mode": "form"}

    def _gz_plano_cobre(self):
        """A fatura do plano vale para as sessões (não cancelada)."""
        self.ensure_one()
        return self.fatura_id if self.fatura_id and \
            self.fatura_id.state != "cancel" else self.env["account.move"]


class ConsultaProcedimentoPlano(models.Model):
    _inherit = "gz.clinica.consulta.procedimento"

    plano_linha_id = fields.Many2one(
        "gz.clinica.plano.tratamento.linha", string="Do plano",
        help="Linha do plano de tratamento que esta sessão executa. Plano "
             "faturado: a sessão fica coberta pela fatura dele. Plano sem "
             "fatura: a sessão é cobrada normalmente. Em ambos, a linha do "
             "plano fica executada.")

    @api.constrains("plano_linha_id", "procedimento_id", "consulta_id")
    def _check_plano_linha(self):
        for linha in self.filtered("plano_linha_id"):
            item = linha.plano_linha_id
            if item.procedimento_id != linha.procedimento_id:
                raise ValidationError(_(
                    "A linha do plano é de %(a)s, e o procedimento lançado "
                    "é %(b)s.") % {"a": item.procedimento_id.display_name,
                                   "b": linha.procedimento_id.display_name})
            if item.plano_id.paciente_id != linha.consulta_id.paciente_id:
                raise ValidationError(_(
                    "O plano escolhido é de outro paciente."))

    def _gz_aplicar_plano(self):
        """Marca a linha do plano executada e, se faturado, cobre a sessão."""
        for linha in self.filtered("plano_linha_id"):
            item = linha.plano_linha_id
            if not item.executado:
                item.sudo().write({
                    "executado": True,
                    # Em qual atendimento: a regra de 30/08 exige consulta
                    # na execução, e sem isto a sessão era recusada
                    # (26/09/2026).
                    "consulta_execucao_id": linha.consulta_id.id,
                    "data_execucao": fields.Date.context_today(self)})
            fatura = item.plano_id._gz_plano_cobre()
            if fatura and not linha.fatura_id:
                linha.fatura_id = fatura.id

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        registros._gz_aplicar_plano()
        return registros

    def write(self, vals):
        resultado = super().write(vals)
        if "plano_linha_id" in vals:
            self._gz_aplicar_plano()
        return resultado
