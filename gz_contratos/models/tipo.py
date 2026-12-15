# -*- coding: utf-8 -*-
"""Tipo de contrato: o que ele é, como se assina e o que acontece depois."""
from odoo import _, api, fields, models


class GzContratoTipo(models.Model):
    _name = "gz.contrato.tipo"
    _description = "Tipo de contrato"
    _order = "sequence, name"

    name = fields.Char(string="Tipo", required=True,
                       help="Ex.: Adesão, Inclusão de dependentes, "
                            "Cancelamento, CLT, PJ.")
    codigo = fields.Char(
        string="Prefixo", required=True, size=8,
        help="Prefixo da numeração. Ex.: ADE → ADE/2026/0001.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    descricao = fields.Text(help="Quando usar este tipo.")
    modelo_id = fields.Many2one(
        "gz.contrato.modelo", string="Modelo padrão",
        help="Texto usado ao criar um contrato deste tipo.")
    efeito = fields.Selection(
        [("nenhum", "Nenhum — só o documento assinado")],
        string="Efeito ao concluir", default="nenhum", required=True,
        help="O que o sistema faz quando TODOS assinam. Os efeitos da "
             "clínica (adesão, inclusão, cancelamento) vêm do módulo de "
             "integração com a clínica.")
    ordem = fields.Selection([
        ("paralela", "Todos ao mesmo tempo"),
        ("sequencial", "Em sequência, pela ordem das partes"),
    ], string="Ordem de assinatura", default="sequencial", required=True,
        help="Em sequência: contratante, depois testemunhas, depois a "
             "empresa — a empresa só assina o que o cliente já assinou.")
    empresa_assina = fields.Boolean(
        string="Empresa assina", default=True,
        help="Ligado: a empresa do contrato entra como Contratada — o "
             "representante dela (Empresas › aba Certificado Digital) ou, sem "
             "ele, a própria empresa. Desligado: só o contratante assina; a "
             "autenticidade do lado da empresa vem do selo digital aplicado ao "
             "PDF, com o certificado da empresa do contrato.")
    exigir_testemunhas = fields.Boolean(
        string="Exigir testemunhas",
        help="O contrato só é enviado com o número de testemunhas abaixo.")
    qtd_testemunhas = fields.Integer(
        string="Quantidade de testemunhas", default=2,
        help="Duas é o usual para força de título executivo.")
    testemunha_ids = fields.Many2many(
        "res.partner", string="Testemunhas padrão",
        help="Incluídas automaticamente em cada contrato deste tipo; podem "
             "ser trocadas no contrato.")
    sequence_id = fields.Many2one("ir.sequence", readonly=True, copy=False,
                                  help="Numeração deste tipo.")

    _codigo_unico = models.Constraint("unique(codigo)",
                                      "Já existe um tipo com este prefixo.")

    @api.model_create_multi
    def create(self, vals_list):
        tipos = super().create(vals_list)
        for tipo in tipos:
            tipo.sequence_id = self.env["ir.sequence"].sudo().create({
                "name": _("Contrato: %s") % tipo.name,
                "code": "gz.contrato.%s" % tipo.codigo.lower(),
                "prefix": "%s/%%(year)s/" % tipo.codigo.upper(),
                "padding": 4, "company_id": False,
            })
        return tipos

    def _gz_proximo_numero(self):
        self.ensure_one()
        return self.sequence_id.sudo().next_by_id()
