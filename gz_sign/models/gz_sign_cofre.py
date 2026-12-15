# -*- coding: utf-8 -*-
"""Cofre de documentos assinados (24/09/2026).

Tudo o que foi assinado — contratos, espelhos de ponto, termos,
aceites —, num lugar só: lista com data, empresa, signatários, código de
integridade e selo; relatório por período; pacote ZIP para auditoria.
Todo download entra na trilha do documento ("Documento baixado").
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class GzSignRequestCofre(models.Model):
    _inherit = "gz.sign.request"

    signatarios_resumo = fields.Char(
        string="Signatários", compute="_compute_signatarios_resumo",
        help="Quem assinou o documento.")

    @api.depends("signatario_ids.nome")
    def _compute_signatarios_resumo(self):
        for pedido in self:
            pedido.signatarios_resumo = ", ".join(
                pedido.signatario_ids.mapped("nome"))

    def action_gz_baixar_assinado(self):
        """Download do PDF final, registrado na trilha.

        Botão: a leitura do pedido é conferida antes do registro na trilha (que grava em `sudo`) —
        o `call_kw` não confere acesso aos ids (INTA4, 16/10/2026, item A.5)."""
        self.ensure_one()
        self.check_access("read")
        if self.state != "assinado" or not self.documento_assinado:
            raise UserError(_("O documento ainda não foi assinado por todos."))
        self._gz_log("baixado", notas=_("Baixado do Cofre por %s")
                     % self.env.user.name)
        return {"type": "ir.actions.act_url", "target": "self",
                "url": "/web/content/gz.sign.request/%s/documento_assinado"
                       "?download=true" % self.id}


class GzSignCofreRelatorio(models.TransientModel):
    _name = "gz.sign.cofre.relatorio"
    _description = "Relatório de documentos assinados"

    data_inicio = fields.Date(
        string="De", required=True,
        default=lambda s: fields.Date.context_today(s).replace(day=1),
        help="Primeiro dia do período (data de conclusão).")
    data_fim = fields.Date(
        string="Até", required=True, default=fields.Date.context_today,
        help="Último dia do período (data de conclusão).")
    company_ids = fields.Many2many(
        "res.company", string="Empresas",
        default=lambda s: s.env.companies,
        help="Vazio: todas as empresas a que você tem acesso.")

    def _gz_documentos(self):
        self.ensure_one()
        if self.data_fim < self.data_inicio:
            raise UserError(_("A data final é anterior à inicial."))
        dominio = [("state", "=", "assinado"),
                   ("data_conclusao", ">=", fields.Datetime.to_datetime(
                       self.data_inicio)),
                   ("data_conclusao", "<", fields.Datetime.to_datetime(
                       self.data_fim) + timedelta(days=1))]
        if self.company_ids:
            dominio.append(("company_id", "in", self.company_ids.ids))
        documentos = self.env["gz.sign.request"].search(
            dominio, order="data_conclusao asc")
        if not documentos:
            raise UserError(_("Nenhum documento assinado no período."))
        return documentos

    def action_imprimir(self):
        return self.env.ref("gz_sign.action_report_gz_sign_cofre"
                            ).report_action(self)

    def action_zip(self):
        self._gz_documentos()  # recusa período vazio antes de abrir a URL
        return {"type": "ir.actions.act_url", "target": "self",
                "url": "/gz/sign/cofre/zip/%s" % self.id}
