# -*- coding: utf-8 -*-
"""Subcategorias novas (27/09/2026).

1. Os exames de urina saem de Bioquímica para Urinálise; os funcionais saem
   de Outros para Exames cardiológicos, Endoscopia e Neurofisiologia — SÓ
   se ainda estiverem onde o módulo os pôs. O que a clínica mudou à mão
   fica como está.
2. Os exames novos recebem subcategoria e sinônimos (só onde vazio).
"""
import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.gz_clinica.models.exame_catalogo_subcategoria import MOVER_DE_FABRICA

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {"active_test": False})
    movidos = 0
    for nova, (antiga, exames) in MOVER_DE_FABRICA.items():
        destino = env.ref("gz_clinica.exame_subcategoria_%s" % nova, raise_if_not_found=False)
        origem = env.ref("gz_clinica.exame_subcategoria_%s" % antiga, raise_if_not_found=False)
        if not destino:
            continue
        for xid in exames:
            exame = env.ref("gz_clinica.exame_%s" % xid, raise_if_not_found=False)
            if exame and exame.subcategoria_id == origem:
                exame.subcategoria_id = destino
                movidos += 1
    env["gz.clinica.exame.catalogo"]._gz_classificar_catalogo()
    _logger.info("GZ Clínica: %s exame(s) mudaram para a subcategoria nova.", movidos)
