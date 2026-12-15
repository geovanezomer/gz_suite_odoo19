# -*- coding: utf-8 -*-
"""Remove a view do botão de assinatura na fatura.

**O que aconteceu.** A primeira versão punha "Pedir assinatura" no
cabeçalho da fatura, ao lado da assinatura nativa do portal — duas
telas para o mesmo ato, e ninguém sabendo qual usar.

A decisão foi ter um sistema só: o nativo assume onde existe, e o
`gz_sign` cobre o que ele não alcança.

**Por que uma migração.** Remover o XML do módulo NÃO apaga a
`ir.ui.view` já criada no banco. Ela continua referenciando
`action_gz_sign_enviar`, que deixou de existir em `account.move`, e o
Odoo recusa carregar o registro inteiro:

    action_gz_sign_enviar não é uma ação válida em account.move

O erro aponta o `gz_addons/views/account_move_views.xml` — outro
arquivo, que só tem o azar de herdar a mesma view nativa. Procurar o
defeito ali seria perder tempo no lugar errado.

`pre-migrate` porque precisa acontecer ANTES de o Odoo tentar validar
as views da atualização.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    # Apaga por XML ID: é o identificador estável, e apagar por nome
    # correria o risco de pegar view de outro módulo.
    cr.execute("""
        DELETE FROM ir_ui_view
         WHERE id IN (
            SELECT res_id FROM ir_model_data
             WHERE module = 'gz_sign'
               AND model = 'ir.ui.view'
               AND name = 'view_move_form_gz_sign')
    """)
    views = cr.rowcount

    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'gz_sign'
           AND model = 'ir.ui.view'
           AND name = 'view_move_form_gz_sign'
    """)

    _logger.info(
        "GZ Sign: %s view(s) do botão de assinatura na fatura "
        "removida(s). O caminho da assinatura de venda passa a ser o "
        "portal nativo.", views)
