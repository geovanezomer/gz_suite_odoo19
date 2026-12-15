# -*- coding: utf-8 -*-
"""Cria as regras de allow-list dos modelos financeiros recém-adicionados.

``GZ_AREAS['financeiro']`` ganhou os wizards nativos do ``account``, os
relatórios e o ativo imobilizado do ``base_accounting_kit`` e o orçamento.
Acrescentar à lista não basta: ``gz_liberar`` só roda quando alguém clica
no botão, e quem já tinha liberado antes nunca ganharia acesso aos modelos
novos — foi exatamente assim que ``account.report`` e
``account.move.reversal`` apareceram como "bloqueados pelo gateway" sem
que ninguém tivesse decidido bloqueá-los.

``preservar_existentes=True`` é deliberado: regras já configuradas ficam
como estão. A migração só preenche o buraco, não impõe uma postura.

**As regras novas nascem somente-leitura.** A primeira versão desta
migração concedia escrita, o que numa base que deliberadamente mantinha
tudo em leitura significaria abrir ~40 modelos sem que ninguém tivesse
decidido. ``preservar_existentes`` protege o que já existia e não protege
a *intenção* por trás. Quem quiser escrita clica em "Liberar operação";
quem quiser exclusão, em "Liberar total". Migração não é lugar para
decidir o que o assistente pode gravar.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})

    resumo = env['ai.tool.access'].gz_liberar(
        areas=['financeiro'],
        escrita=False,
        exclusao=False,
        preservar_existentes=True,
    )
    _logger.info(
        'GZ MCP 24.0: allow-list financeira — %s regra(s) criada(s) em '
        'SOMENTE-LEITURA, %s preservada(s), %s modelo(s) ignorado(s) por '
        'não estarem instalados nesta base.',
        len(resumo['criados']), len(resumo['preservados']),
        len(resumo['ignorados']),
    )
    if resumo['criados']:
        _logger.info(
            'GZ MCP 24.0: novos modelos liberados para leitura — %s. '
            'Para conceder escrita, use o botão "Liberar operação" em '
            'MCP Gateway → Configuration → Tool Access Rules.',
            ', '.join(sorted(resumo['criados'])))
    if resumo['ignorados']:
        # Não é erro: `account.merge.wizard` e os modelos do
        # `base_account_budget` só existem se os módulos correspondentes
        # estiverem instalados. Logar ajuda a diferenciar "não instalado"
        # de "nome do modelo errado", que foi o que aconteceu com
        # `account.asset` (Enterprise) versus `account.asset.asset` (kit).
        _logger.info('GZ MCP 24.0: ignorados (modelo ausente na base) — %s',
                     ', '.join(sorted(resumo['ignorados'])))

    # Modo estrito ligado por padrão. Gravado explicitamente para que o
    # valor apareça em Parâmetros de Sistema — o default implícito no
    # código é invisível para quem procura a configuração.
    params = env['ir.config_parameter'].sudo()
    if not params.get_param('mcp_gateway.busca_estrita'):
        params.set_param('mcp_gateway.busca_estrita', 'True')
        _logger.info('GZ MCP 24.0: busca estrita ativada '
                     '(campo ou filtro inexistente passa a levantar erro).')
