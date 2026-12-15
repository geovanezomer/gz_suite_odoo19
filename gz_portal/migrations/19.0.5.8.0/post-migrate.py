# -*- coding: utf-8 -*-
"""Regra de notificação do portal: família pelo vínculo (22/09/2026).

A regra está em `<data noupdate="1">`: o `-u` NÃO reescreve o
`domain_force` que já está no banco. Sem esta migração, produção
continuaria filtrando por `child_ids` — que ficou vazio quando a família
passou a ser o registro do convênio — e o titular deixaria de ver as
notificações dos dependentes, em silêncio.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

DOMINIO = """['|',
 ('paciente_id', '=', user.partner_id.id),
 ('paciente_id', 'in', user.partner_id.gz_dependente_ids.ids)]"""


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    regra = env.ref("gz_portal.rule_notificacao_portal",
                    raise_if_not_found=False)
    if not regra:
        _logger.warning("gz_portal 19.0.5.8.0: regra de notificação não "
                        "encontrada — nada a atualizar.")
        return
    regra.write({"domain_force": DOMINIO})
    _logger.info("gz_portal 19.0.5.8.0: regra de notificação lê a família "
                 "pelo vínculo do convênio.")
