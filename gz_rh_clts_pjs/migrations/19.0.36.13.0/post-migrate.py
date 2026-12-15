# -*- coding: utf-8 -*-
"""Valores por unidade (`gz.pj.valor`), 04/12/2026.

A tabela nasce VAZIA: nenhum valor do cadastro vira linha aqui. A carga
inicial é feita depois, pelo MCP, com prévia e com as datas confirmadas pelo
financeiro. Sem linha, o repasse continua usando o padrão do cadastro.

O que esta migração faz: cria a regra do MCP para o modelo novo (ler, criar e
alterar; sem excluir), se ainda não houver. O `post_init_hook` só roda na
instalação, e numa base que já tem o módulo a regra não nasceria.
Nenhum dado de negócio é criado, alterado ou apagado.
"""
import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.gz_rh_clts_pjs.hooks import gz_semear_acessos_mcp

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    criados = gz_semear_acessos_mcp(env, nomes={"gz.pj.valor"})
    _logger.info("gz_rh_clts_pjs 19.0.36.13.0: valores por unidade criados "
                 "vazios; regra do MCP para gz.pj.valor %s.",
                 "criada" if criados else "mantida (já existia ou sem MCP)")
