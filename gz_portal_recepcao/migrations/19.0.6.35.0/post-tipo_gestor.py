# -*- coding: utf-8 -*-
"""Obra 2811 (F2.1): as tarefas ABERTAS do gestor agendadas pelo balcão (multa do cancelamento,
desistência, papéis da semana, "Não fui eu", aditivo com e-mail) passam ao tipo "Gestão de
contratos" e aparecem na caixa "Para o gestor". Idempotente (só o que ainda está no tipo "A
fazer"); loga quantas por assunto (`models/migracao_2811.py`). Não apaga nada."""
from odoo import SUPERUSER_ID, api

from odoo.addons.gz_portal_recepcao.models.migracao_2811 import tarefas_para_o_gestor


def migrate(cr, version):
    if not version:
        return
    tarefas_para_o_gestor(api.Environment(cr, SUPERUSER_ID, {}))
