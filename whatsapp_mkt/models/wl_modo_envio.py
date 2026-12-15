# Copyright (C) 2026 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
"""Modo de envio do WhatsApp (FW1, 22/10/2026): o padrão na instalação e na atualização.

A chave `gz_whatsapp.modo_envio` é global (as cinco empresas usam o mesmo número). Decisão do
dono: o padrão é RESTRITO. `_wl_garantir_padrao` roda a cada instalação/atualização do Whats MKT
(`data/modo_envio.xml`) e só grava se a chave NÃO existe — quem escolheu "Normal" continua Normal.
"""
from odoo import api, models

from .wl_provider import MODO_RESTRITO, PARAM_MODO_ENVIO


class WlModoEnvio(models.AbstractModel):
    _name = "wl.modo.envio"
    _description = "Modo de envio do WhatsApp"

    @api.model
    def _wl_garantir_padrao(self):
        ICP = self.env["ir.config_parameter"].sudo()
        if not ICP.get_param(PARAM_MODO_ENVIO):
            ICP.set_param(PARAM_MODO_ENVIO, MODO_RESTRITO)
        return True
