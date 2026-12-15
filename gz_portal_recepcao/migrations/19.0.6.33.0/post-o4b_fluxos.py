# -*- coding: utf-8 -*-
"""Onda 4 · O4B (C6/SEG-1): a folha de assinatura impressa passa a trazer o código.

Grava a hora da atualização em `gz_portal_recepcao.papel_codigo_desde`: o termo criado ANTES e
ainda não impresso com o código (a folha dele, já impressa e talvez já assinada, não tem código) é
aceito sem o código ao anexar o papel, marcado "sem código" — ninguém volta para assinar de novo.
Idempotente: não regrava a hora se ela já existe. Não apaga nada."""
import logging

from odoo import SUPERUSER_ID, api, fields

_logger = logging.getLogger(__name__)

PARAMETRO = "gz_portal_recepcao.papel_codigo_desde"


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    parametros = env["ir.config_parameter"].sudo()
    if parametros.get_param(PARAMETRO):
        return
    agora = fields.Datetime.to_string(fields.Datetime.now())
    parametros.set_param(PARAMETRO, agora)
    _logger.info("Gestão de Contratos: código da folha de assinatura a partir de %s (UTC)", agora)
