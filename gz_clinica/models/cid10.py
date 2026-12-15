# -*- coding: utf-8 -*-
from odoo import fields, models


class Cid10(models.Model):
    _name = "gz.clinica.cid10"
    _description = "CID-10 — Classificação Internacional de Doenças"
    _order = "codigo"
    _rec_name = "display_name_cid"

    codigo = fields.Char("Código", required=True, index=True, help="Código na classificação CID-10.")
    descricao = fields.Char("Descrição", required=True, help="Nome do diagnóstico.")
    capitulo = fields.Char("Capítulo", help="Capítulo da CID-10.")
    display_name_cid = fields.Char(compute="_compute_display_name_cid", store=True, help="Código e descrição juntos, para busca.")

    _codigo_uniq = models.Constraint(
        "unique(codigo)",
        "Já existe um código CID-10 igual a este.",
    )

    def _compute_display_name_cid(self):
        for rec in self:
            capitulo = f" — {rec.capitulo}" if rec.capitulo else ""
            rec.display_name_cid = f"CID: {rec.codigo} - {rec.descricao}{capitulo}"

    def action_recompute_display_names(self):
        """Força o recálculo de display_name_cid para todos os registros.
        Necessário porque o campo é store=True e carregado via CSV — mudanças
        na lógica de exibição não recalculam automaticamente registros já
        existentes. Chamado via <function> a cada atualização do módulo."""
        todos = self.search([])
        todos._compute_display_name_cid()

    def _get_import_templates(self):
        """Botão 'Baixar modelo' na tela de importação do CID-10."""
        return [{
            "label": "Baixar modelo para CID-10",
            "template": "/gz_clinica/static/src/import_templates/modelo_import_cid10.xlsx",
        }]
