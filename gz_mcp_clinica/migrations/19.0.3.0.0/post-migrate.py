# -*- coding: utf-8 -*-
"""Semeia as permissões dos modelos acrescentados em 26/09/2026.

O `post_init_hook` só roda na INSTALAÇÃO; numa base que já tem o módulo,
os modelos novos da área clínica ficariam sem acesso. O semeador cria só
o que falta e nunca altera o que o administrador já configurou.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["ai.tool.access"]._gz_semear_clinica()
