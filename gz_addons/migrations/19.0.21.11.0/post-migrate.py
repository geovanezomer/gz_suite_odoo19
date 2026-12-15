# -*- coding: utf-8 -*-
"""Recompõe a implicação Settings → "Modo debug" (26/09/2026).

O grupo é criado num arquivo `noupdate`, e a relação de implicação com
`base.group_system` se perdeu na produção (nenhum grupo implicava o
"Modo debug", nenhum usuário o tinha). Com a restrição do modo
desenvolvedor ligada, NINGUÉM conseguia ativá-lo. Como o arquivo é
`noupdate`, a atualização do módulo não recompunha a relação — daí a
migração, idempotente.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    debug = env.ref("gz_addons.group_gz_debug", raise_if_not_found=False)
    system = env.ref("base.group_system", raise_if_not_found=False)
    if debug and system and debug not in system.implied_ids:
        system.write({"implied_ids": [(4, debug.id)]})
