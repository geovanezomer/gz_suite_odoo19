# -*- coding: utf-8 -*-
"""O caminho da emissão rápida, sabendo do atendimento.

A emissão rápida recebe, emite recibo/NFS-e e entrega ao cliente
(`gz.emissao.registro.gz_processar`). Aqui ela ganha só o que precisa para
cobrar uma CONSULTA, sem um segundo caminho de dinheiro:

* o registro guarda a consulta (`gz_consulta_id`);
* a fatura sai das LINHAS do atendimento — uma por procedimento, no
  titular, pelo preço COPIADO na linha (`_gz_vals_fatura` do gz_clinica, o
  mesmo do "Gerar fatura") — e as linhas recebem a fatura, o que baixa a
  pendência;
* o tomador é o "Faturar para" da consulta, nunca um cadastro novo;
* o teto de valor da tela pública não vale: ele existe porque lá o valor é
  DIGITADO num link sem login; aqui o valor vem da linha e quem cobra está
  identificado.

A consulta chega pelo contexto `gz_cobranca_consulta_id`, posto só pela
janela "Cobrar no balcão" (`cobranca_balcao.py`). Assim nenhuma linha do
gz_emissao_rapida mudou.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

#: chave de contexto com o id da consulta sendo cobrada no balcão
CTX_CONSULTA = "gz_cobranca_consulta_id"


class GzEmissaoRegistroBalcao(models.Model):
    _inherit = "gz.emissao.registro"

    gz_consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Atendimento", readonly=True,
        index="btree_not_null", ondelete="restrict", copy=False,
        help="Consulta cobrada no balcão por este registro. Vazio = emissão "
             "pela tela pública, sem atendimento.")

    @api.model_create_multi
    def create(self, vals_list):
        consulta_id = self.env.context.get(CTX_CONSULTA)
        if consulta_id:
            for vals in vals_list:
                vals.setdefault("gz_consulta_id", consulta_id)
        return super().create(vals_list)

    def _resolver_parceiro(self, dados):
        """Na consulta, o tomador é o "Faturar para" (o titular da família)."""
        self.ensure_one()
        if not self.gz_consulta_id:
            return super()._resolver_parceiro(dados)
        parceiro = self.gz_consulta_id.sudo().faturar_para_id
        if not parceiro:
            raise UserError(_("Defina para quem faturar."))
        return parceiro

    def _criar_fatura(self, partner):
        """A fatura do atendimento, pelas linhas — e a pendência baixada.

        Mesmo estado que o "Gerar fatura" deixa: as linhas cobradas apontam
        para a fatura, e a consulta a recebe como principal quando não tem
        outra válida (com a principal já confirmada, esta é a complementar).
        A diferença é a confirmação: a pessoa conferiu as linhas e o total na
        janela (decisão Q13), então a fatura já sai confirmada.
        """
        self.ensure_one()
        if not self.gz_consulta_id:
            return super()._criar_fatura(partner)
        consulta = self.gz_consulta_id.sudo()
        company = self.company_id
        pendentes = consulta._gz_procedimentos_a_faturar()
        if not pendentes:
            raise UserError(_("Nada a cobrar neste atendimento."))
        diario = self.env["account.journal"].sudo().search([
            ("type", "=", "sale"), ("company_id", "=", company.id),
        ], limit=1)
        if not diario:
            raise UserError(_("Nenhum diário de vendas em %s.") % company.name)
        vals = consulta._gz_vals_fatura(pendentes)
        vals.update({
            "partner_id": partner.id,
            "journal_id": diario.id,
            "invoice_date": self._gz_hoje(),
        })
        move = self.env["account.move"].sudo().with_company(company).create(
            vals)
        # Imposto somado no produto do procedimento faria a fatura passar do
        # valor conferido na janela, e o recebimento a deixaria em aberto.
        if company.currency_id.compare_amounts(move.amount_total,
                                               self.valor) != 0:
            raise UserError(_(
                "A fatura somaria R$ %(fatura).2f, mas os procedimentos somam "
                "R$ %(linhas).2f — há imposto no produto do procedimento. "
                "Fale com o financeiro antes de cobrar."
            ) % {"fatura": move.amount_total, "linhas": self.valor})
        move.action_post()
        principal = consulta.fatura_id
        pendentes.write({"fatura_id": move.id})
        if not principal or principal.state == "cancel":
            consulta.fatura_id = move.id
        return move


class GzEmissaoLinkBalcao(models.Model):
    _inherit = "gz.emissao.link"

    gz_usuario_id = fields.Many2one(
        "res.users", string="Usuário do balcão", readonly=True, copy=False,
        index="btree_not_null", ondelete="restrict",
        help="Operador criado pela cobrança no balcão da consulta: diz quem "
             "cobrou. Nasce arquivado — a tela pública só aceita link ativo.")

    @api.model
    def _gz_link_do_balcao(self, usuario, company):
        """O operador (arquivado) deste usuário nesta unidade."""
        Link = self.sudo().with_context(active_test=False)
        link = Link.search([("gz_usuario_id", "=", usuario.id),
                            ("company_id", "=", company.id)], limit=1)
        if not link:
            link = Link.create({
                "name": _("Balcão — %s") % usuario.name,
                "company_id": company.id,
                "gz_usuario_id": usuario.id,
                "active": False,
            })
        return link


class ResCompanyBalcao(models.Model):
    _inherit = "res.company"

    def gz_emissao_validar_valor(self, valor):
        if self.env.context.get(CTX_CONSULTA):
            return None
        return super().gz_emissao_validar_valor(valor)
