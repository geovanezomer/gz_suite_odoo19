# -*- coding: utf-8 -*-
"""Obra 0811 — ganchos de DADOS do visual novo (PLANO.md §5.3; parecer UIX §5.3).

Stubs: quem precisa estende com `_inherit = "gz.recepcao.consulta"` + `super()` e soma ao resultado.
- `_gz_ficha_extra(pedido)` → dict que a ficha/andamento recebe em `extra` (o L3 passa para os slots).
- `_gz_o_que_fazer(unidade)` → lista de itens do "O que fazer agora" do Meu dia (o L2 desenha), cada um
  `{"ordem": int, "tom": "perigo|alerta|info|neutro|ok", "selo": str, "titulo": str, "detalhe": str,
  "url": str|None, "form": {"action": str, "botao": str}|None}` (ordenado por `ordem`).
"""
from odoo import api, models


class GzRecepcaoConsultaGanchosVisual(models.AbstractModel):
    _inherit = "gz.recepcao.consulta"

    @api.model
    def _gz_ficha_extra(self, pedido):
        return {}

    @api.model
    def _gz_o_que_fazer(self, unidade):
        return []
