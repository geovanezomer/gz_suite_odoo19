# -*- coding: utf-8 -*-
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for evento in ("adesao", "inclusao", "exclusao", "cancelamento"):
        tipo = env.ref("gz_contratos_clinica.tipo_termo_%s" % evento,
                       raise_if_not_found=False)
        modelo = env.ref("gz_contratos_clinica.modelo_termo_%s" % evento,
                         raise_if_not_found=False)
        if tipo and modelo and not tipo.modelo_id:
            tipo.modelo_id = modelo
