# -*- coding: utf-8 -*-
"""Hash de token de acesso — o helper compartilhado da casa.

A regra que este arquivo materializa: **campo chamado "token" não
guarda o claro**. O banco fica com o SHA-256; o claro existe uma vez,
na resposta de quem o gerou. Um dump vazado entrega hashes — inúteis,
porque SHA-256 não volta.

Sem salt, de propósito: os tokens da casa são `secrets.token_urlsafe(32)`
— 256 bits aleatórios. Salt protege senha FRACA contra rainbow table;
aqui não há senha fraca, e o salt quebraria a busca por igualdade que
os portões fazem a cada requisição.

Nasceu no ``gz_clinica`` (sessões da API do paciente, migração
19.0.49.0.2) e veio para o ``gz_base`` quando um segundo módulo
precisou do mesmo padrão. Quem for usar:

    from odoo.addons.gz_base.models.gz_token import gz_hash_token

e grave ``gz_hash_token(claro)`` — a comparação no portão é
``registro.token == gz_hash_token(claro_do_header)``.

Onde NÃO se aplica: token que precisa ser RE-EXIBIDO ao operador
(ex.: o link da tela pública do ``gz_emissao_rapida``, cuja URL é
reconstruída da view e do recibo). Hash ali exigiria o fluxo
"mostrar uma vez + rotação" — decisão de operação, não de código.
"""
import hashlib


def gz_hash_token(token):
    """SHA-256 em hex (64 caracteres) do token em claro."""
    return hashlib.sha256(token.encode()).hexdigest()
