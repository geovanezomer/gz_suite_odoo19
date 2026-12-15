# -*- coding: utf-8 -*-
"""Categoria clínica dos painéis de exames (26/09/2026).

Com 26 painéis a lista suspensa da requisição ainda se lia de uma vez;
indo para 40 a 50, vira rolagem. A categoria dá filtro, agrupamento e
busca ("cardio" acha os cardiometabólicos) — e só isso.

De propósito, NÃO há "tipo", faixa etária, sexo, prioridade nem exame
principal/complementar: sem regra clínica automática (que o módulo não
faz, por princípio) esses campos seriam decorativos, e um segundo eixo
de classificação faz cada pessoa classificar de um jeito. O painel é um
ORGANIZADOR de exames; a decisão clínica é do profissional.
"""
from odoo import api, fields, models


class GzClinicaExamePainelCategoria(models.Model):
    _name = "gz.clinica.exame.painel.categoria"
    _description = "Categoria de painel de exames"
    _order = "sequence, name"

    name = fields.Char("Categoria", required=True, translate=True,
                       help="Área clínica que agrupa os painéis.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    painel_ids = fields.One2many(
        "gz.clinica.exame.painel", "categoria_id", string="Painéis")
    painel_count = fields.Integer(
        "Painéis", compute="_compute_painel_count")

    _name_unique = models.Constraint(
        "unique(name)", "Já existe uma categoria com este nome.")

    def _compute_painel_count(self):
        grupos = self.env["gz.clinica.exame.painel"]._read_group(
            [("categoria_id", "in", self.ids)], ["categoria_id"], ["__count"])
        total = {categoria.id: n for categoria, n in grupos}
        for rec in self:
            rec.painel_count = total.get(rec.id, 0)


class GzClinicaExamePainelComCategoria(models.Model):
    _inherit = "gz.clinica.exame.painel"

    # Buscar pelo nome OU pela categoria na lista suspensa da requisição.
    _rec_names_search = ["name", "categoria_id.name"]

    categoria_id = fields.Many2one(
        "gz.clinica.exame.painel.categoria", string="Categoria",
        index=True, ondelete="restrict",
        help="Área clínica do painel. Em branco = ainda não classificado.")
    gz_uso_12m = fields.Integer(
        "Usos (12 meses)", compute="_compute_gz_uso",
        help="Requisições em que o painel foi aplicado nos últimos 12 "
             "meses. Painel parado há um ano é candidato a revisão.")
    gz_ultimo_uso = fields.Datetime(
        "Último uso", compute="_compute_gz_uso")

    def _compute_gz_uso(self):
        from dateutil.relativedelta import relativedelta
        desde = fields.Datetime.now() - relativedelta(months=12)
        Exame = self.env["gz.clinica.exame"].sudo()
        uso = {p.id: (n, ultimo) for p, n, ultimo in Exame._read_group(
            [("gz_paineis_usados_ids", "in", self.ids),
             ("data_solicitacao", ">=", desde)],
            ["gz_paineis_usados_ids"],
            ["__count", "data_solicitacao:max"])}
        for rec in self:
            n, ultimo = uso.get(rec.id, (0, False))
            rec.gz_uso_12m = n
            rec.gz_ultimo_uso = ultimo

    @api.model
    def name_search(self, name="", domain=None, operator="ilike", limit=100):
        """Painéis da especialidade de quem pede, PRIMEIRO (26/09/2026).

        A requisição passa `gz_especialidade_id` no contexto. Só muda a
        ORDEM da lista: os demais painéis continuam lá, logo abaixo — o
        endocrinologista também pede um pré-operatório."""
        especialidade = self.env.context.get("gz_especialidade_id")
        if not especialidade:
            return super().name_search(name, domain, operator, limit)
        domain = list(domain or [])
        primeiros = super().name_search(
            name, domain + [("especialidade_id", "=", especialidade)],
            operator, limit)
        restante = None if limit is None else limit - len(primeiros)
        if restante is not None and restante <= 0:
            return primeiros
        demais = super().name_search(
            name, domain + [("especialidade_id", "!=", especialidade)],
            operator, restante)
        return primeiros + demais


class GzClinicaExameEspecialidadeSolicitante(models.Model):
    _inherit = "gz.clinica.exame"

    gz_especialidade_solicitante_id = fields.Many2one(
        related="profissional_id.especialidade_id",
        string="Especialidade de quem pede",
        help="Põe primeiro, na lista de painéis, os da especialidade do "
             "profissional que pede os exames.")
