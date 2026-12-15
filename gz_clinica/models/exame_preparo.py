# -*- coding: utf-8 -*-
"""Preparo estruturado dos exames (26/09/2026).

Antes, o preparo era só texto livre no catálogo ("Jejum de 8 horas"),
e ninguém o tinha preenchido. Agora o que é OBJETIVO vira campo — horas
de jejum e coleta pela manhã —, e o texto fica para o que é específico
de cada exame ("primeira urina da manhã").

Na requisição, o preparo é CONSOLIDADO: com glicose (8 h) e lipidograma
(12 h) no mesmo pedido, o paciente faz UM jejum, o maior. É esse texto
que vai impresso na solicitação — e é a base do aviso por WhatsApp.

O preparo é definido pelo LABORATÓRIO (varia entre eles); o sistema não
traz valores de fábrica — a clínica preenche conforme a tabela do seu.
"""
from odoo import api, fields, models


class GzClinicaExameCatalogoPreparo(models.Model):
    _inherit = "gz.clinica.exame.catalogo"

    jejum_horas = fields.Integer(
        "Jejum (horas)", default=0,
        help="Horas de jejum exigidas pelo laboratório. 0 = sem jejum.")
    coleta_manha = fields.Boolean(
        "Coleta pela manhã",
        help="O exame precisa ser colhido pela manhã (ex.: cortisol, "
             "hormônios com variação ao longo do dia).")
    observacao = fields.Char(string="Outras orientações de preparo")

    _jejum_positivo = models.Constraint(
        "CHECK(jejum_horas >= 0 AND jejum_horas <= 24)",
        "O jejum deve estar entre 0 e 24 horas.")


class GzClinicaExamePreparoConsolidado(models.Model):
    _inherit = "gz.clinica.exame"

    preparo_jejum_horas = fields.Integer(
        "Jejum", compute="_compute_preparo",
        help="O MAIOR jejum entre os exames pedidos — o paciente faz um só.")
    preparo_coleta_manha = fields.Boolean(
        "Coleta pela manhã", compute="_compute_preparo")
    preparo_texto = fields.Text(
        "Preparo do paciente", compute="_compute_preparo",
        help="Preparo consolidado dos exames desta requisição. Sai impresso "
             "na solicitação.")

    @api.depends("item_ids.catalogo_id.jejum_horas",
                 "item_ids.catalogo_id.coleta_manha",
                 "item_ids.catalogo_id.observacao")
    def _compute_preparo(self):
        for rec in self:
            exames = rec.item_ids.mapped("catalogo_id")
            jejum, manha, texto = gz_preparo_consolidado(exames)
            rec.preparo_jejum_horas = jejum
            rec.preparo_coleta_manha = manha
            rec.preparo_texto = texto


class GzClinicaConsultaPreparo(models.Model):
    _inherit = "gz.clinica.consulta"

    def _gz_preparo_exames(self):
        """Preparo de TODOS os exames pedidos nesta consulta, consolidado.

        É o que a regra de WhatsApp "Preparo dos exames" envia ao
        paciente quando a consulta termina. Vazio = nada a enviar."""
        self.ensure_one()
        pedidos = self.env["gz.clinica.exame"].sudo().search([
            ("consulta_id", "=", self.id), ("estado", "!=", "cancelado")])
        return gz_preparo_consolidado(
            pedidos.mapped("item_ids.catalogo_id"))[2] or ""


def gz_preparo_consolidado(exames):
    """(jejum, manhã, texto) de um conjunto de exames do catálogo.

    Um só jejum — o MAIOR —, a coleta pela manhã se algum exigir, e as
    orientações específicas de cada exame."""
    jejum = max(exames.mapped("jejum_horas") or [0])
    manha = any(exames.mapped("coleta_manha"))
    linhas = []
    if jejum:
        linhas.append("Jejum de %d horas." % jejum)
    if manha:
        linhas.append("Coleta pela manhã.")
    linhas += ["• %s: %s" % (e.name, e.observacao.strip())
               for e in exames if e.observacao and e.observacao.strip()]
    return jejum, manha, ("\n".join(linhas) or False)
