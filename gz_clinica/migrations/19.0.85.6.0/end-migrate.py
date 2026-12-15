# -*- coding: utf-8 -*-
"""19.0.85.6.0 — P1 da onda 1: a atividade do administrador por convênio com UC de mais de um
titular (a pré-migração marcou o legado; aqui, com o ORM inteiro carregado, só o aviso).

`end-` e não `post-`: roda depois de TODOS os módulos atualizados (`odoo/modules/migration.py`), e a
pasta 19.0.85.6.0 deixa o `post-migrate.py` livre para as outras tarefas da onda 1."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    feitas = env["gz.clinica.paciente.convenio"]._gz_uc_legado_avisar()
    _logger.info("gz_clinica 19.0.85.6.0 (P1): %s atividade(s) \"UC com mais de um titular\" ao "
                 "administrador.", len(feitas))
