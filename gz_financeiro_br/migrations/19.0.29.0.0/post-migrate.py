# -*- coding: utf-8 -*-
"""Remove o menu "Conciliação Bancária" e liga as linhas antigas.

MENU
====
Apontava para o widget do base_accounting_kit. Ficou redundante com
"Conciliar Extratos" — a fila de duas colunas com sugestão e botão
Aceitar. Dois menus para a mesma tarefa, com telas diferentes,
confundem mais que ajudam.

Tirar do XML não basta: o menu continua gravado e apareceria apontando
para uma ação que o módulo não declara mais.

LINHAS ÓRFÃS
============
As linhas importadas antes desta versão não têm `gz_importacao_id` —
foram criadas quando o modelo não existia. Ficam sem arquivo de origem,
e a tela de Extratos importados não as mostra.

Não são inventados registros para elas: o arquivo original não existe
mais, e criar um registro vazio "para não ficar órfão" seria pior —
alguém clicaria em Desfazer achando que reverte uma importação real.
Elas continuam na fila de conciliação normalmente.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    menu = env.ref("gz_financeiro_br.menu_gz_acc_conciliacao",
                   raise_if_not_found=False)
    if menu:
        menu.unlink()
        _logger.info("gz_financeiro_br 19.0.29.0.0: menu 'Conciliação "
                     "Bancária' removido.")

    orfas = env["account.bank.statement.line"].sudo().search_count(
        [("gz_importacao_id", "=", False)])
    if orfas:
        _logger.info(
            "gz_financeiro_br 19.0.29.0.0: %s linha(s) de extrato sem "
            "arquivo de origem (importadas antes desta versão). "
            "Continuam na fila de conciliação; não aparecem em "
            "Extratos importados.", orfas)
