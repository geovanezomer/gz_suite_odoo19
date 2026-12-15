# -*- coding: utf-8 -*-
"""Libera o modelo de e-mail do link para ser regravado (23/09/2026).

Ele nasceu (19.0.2.2.0) marcado `noupdate`. O `-u` preserva registros
`noupdate` — o texto novo (sem o cabeçalho "gz.sign.signer,3", com aviso
de reenvio) NÃO chegaria a produção, e pareceria que a correção falhou.
Pré-migração porque roda ANTES de os dados serem carregados.
"""


def migrate(cr, version):
    cr.execute("""
        UPDATE ir_model_data SET noupdate = false
         WHERE module = 'gz_sign' AND name = 'mail_template_gz_sign_link'
    """)
