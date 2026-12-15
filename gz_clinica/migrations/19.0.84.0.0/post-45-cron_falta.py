# -*- coding: utf-8 -*-
"""Remove a rotina antiga de falta (cron_marcar_faltas, noupdate).

Havia duas rotinas de falta: a diária (`cron_marcar_faltas` →
`cron_marcar_faltas_automaticas`, 24 h, TODAS as filiais — inclusive as
que desligaram a falta automática) e a de hora em hora
(`cron_gz_marcar_faltas`, por filial, com tolerância e ausência). Fica só
a segunda; o método da primeira saiu do código.

O registro é `noupdate` (`cron_data.xml`), então o `-u` não o apaga: sai
aqui, junto com a ação de servidor dele (o cron a referencia com
`ondelete='restrict'`, e sem o cron ela é lixo com código morto).

O `<delete>` de `cron_data.xml` faz o mesmo durante a carga dos dados
(que vem ANTES desta migração); esta fica como garantia explícita para as
bases que vêm da v83, e é inerte quando o registro já não existe.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    cron = env.ref("gz_clinica.cron_marcar_faltas", raise_if_not_found=False)
    if not cron:
        _logger.info("post-45: cron_marcar_faltas já não existe.")
        return
    acao = cron.ir_actions_server_id
    cron.unlink()
    if acao.exists():
        acao.unlink()
    _logger.info("post-45: cron_marcar_faltas (rotina diária de falta) "
                 "removido; fica só cron_gz_marcar_faltas.")
