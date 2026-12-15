# -*- coding: utf-8 -*-
"""Estágio do CRM → evento no Meta (Conversion Leads).

"Quando o lead chegar em Qualificado, avise o Meta com QualifiedLead."
O Meta passa a otimizar os anúncios para quem AVANÇA no funil — e não
só para quem preenche formulário. Ref.: developers.facebook.com/
documentation/ads-commerce/conversions-api/conversion-leads-integration
"""
import re
import unicodedata

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_NOME_EVENTO = re.compile(r"^[A-Za-z][A-Za-z0-9_]{1,39}$")


def evento_do_estagio(nome):
    """"Proposta enviada" → "PropostaEnviada" (sem acento, sem espaço)."""
    texto = "".join(c for c in unicodedata.normalize("NFKD", nome or "")
                    if not unicodedata.combining(c))
    partes = re.findall(r"[A-Za-z0-9]+", texto)
    evento = "".join(p[:1].upper() + p[1:] for p in partes)
    if not evento or not evento[0].isalpha():
        evento = "Etapa" + evento
    return evento[:40]


class GzTrackingCrmRegra(models.Model):
    _name = "gz.tracking.crm.regra"
    _description = "Rastreamento: estágio do CRM enviado ao Meta"
    _order = "sequence, id"
    _rec_name = "stage_id"

    sequence = fields.Integer(related="stage_id.sequence", store=True)
    stage_id = fields.Many2one("crm.stage", "Estágio", required=True, ondelete="cascade")
    evento = fields.Char(
        "Evento no Meta", required=True,
        help="Nome do evento que o Meta recebe quando o lead chega neste "
             "estágio. Ex.: QualifiedLead, Proposta, Purchase.")
    enviar_valor = fields.Boolean(
        "Enviar o valor", help="Manda a receita esperada do lead — use no "
        "estágio de venda, para o Meta otimizar por valor (ROAS).")
    active = fields.Boolean("Ativo", default=True)
    enviados_30d = fields.Integer("Enviados (30 dias)", compute="_compute_enviados")

    _estagio_unico = models.Constraint(
        "unique(stage_id)", "Este estágio já tem uma regra.")

    @api.constrains("evento")
    def _check_evento(self):
        for regra in self:
            if not _NOME_EVENTO.match(regra.evento or ""):
                raise ValidationError(_(
                    "Nome de evento inválido: %s. Use letras e números, sem "
                    "espaço nem acento (ex.: QualifiedLead).") % regra.evento)

    def _compute_enviados(self):
        desde = fields.Datetime.subtract(fields.Datetime.now(), days=30)
        contagem = {nome: n for nome, n in self.env["gz.tracking.event"].sudo()._read_group(
            [("origem", "like", "crm.lead,%"), ("estado", "=", "enviado"),
             ("create_date", ">=", desde)], ["name"], ["__count"])}
        for regra in self:
            regra.enviados_30d = contagem.get(regra.evento, 0)

    @api.model
    def _gz_sugerir(self):
        """Uma regra por estágio que ainda não tem, para a pessoa só ligar:
        o de VENDA ligado (Purchase, com valor); os intermediários
        desligados, com o nome já sugerido; o primeiro fica de fora — o
        Lead já sai do formulário do site."""
        existentes = set(self.with_context(active_test=False).search([]).mapped("stage_id").ids)
        estagios = self.env["crm.stage"].search([], order="sequence, id")
        primeiro = estagios[:1]
        for estagio in estagios:
            if estagio.id in existentes or estagio == primeiro:
                continue
            ganho = bool(estagio.is_won)
            self.create({
                "stage_id": estagio.id,
                "evento": "Purchase" if ganho else evento_do_estagio(estagio.name),
                "enviar_valor": ganho, "active": ganho,
            })
        return True
