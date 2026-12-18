# -*- coding: utf-8 -*-
"""RT27 fase 1 (item C): a vigência 2027 termina em 31/12/2027 e a 2028 nasce DESATIVADA.

Só chama o dono ``gz.aliquota.ibscbs._gz_rt_separar_2028`` (idempotente: muda a linha 2027 só se
ela ainda terminar em 2028-12-31; cria a 2028 só se nenhuma linha geral cobrir 2028). Nenhuma
outra criação por migração: contas e impostos continuam só pelo ato de ligar.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["gz.aliquota.ibscbs"]._gz_rt_separar_2028()
