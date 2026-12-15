# -*- coding: utf-8 -*-
"""Mudar a tolerância do holerite recompute quem já estava conferido.

26/09/2026 — o mesmo padrão registrado quatro vezes no MCP ("quem
recomputa este número quando a origem dele muda?"). `situacao` e
`diferenca` do holerite são ARMAZENADOS e leem `gz_rh.holerite_tolerancia`,
que é PARÂMETRO — e parâmetro não entra em `@api.depends`. Apertar a
tolerância deixava holerites "convergentes" pela regra antiga; afrouxar,
"divergentes" que já cabiam na nova.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

_CHAVE = "gz_rh.holerite_tolerancia"


class IrConfigParameterToleranciaHolerite(models.Model):
    _inherit = "ir.config_parameter"

    def _gz_recomputar_holerites(self):
        Holerite = self.env.get("gz.holerite.importado")
        if Holerite is None:
            return 0
        alvo = Holerite.sudo().with_context(active_test=False).search([])
        if alvo:
            alvo._compute_situacao()
            _logger.info("GZ RH: tolerância do holerite mudou — situação "
                         "recomputada em %s holerite(s).", len(alvo))
        return len(alvo)

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        if any(v.get("key") == _CHAVE for v in vals_list):
            self._gz_recomputar_holerites()
        return registros

    def write(self, vals):
        resultado = super().write(vals)
        if "value" in vals and any(p.key == _CHAVE for p in self):
            self._gz_recomputar_holerites()
        return resultado
