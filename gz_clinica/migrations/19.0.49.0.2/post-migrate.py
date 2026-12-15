# -*- coding: utf-8 -*-
"""Converte os tokens de sessão em claro para SHA-256.

A partir da 19.0.49.0.2, o banco guarda o HASH do token e a
autenticação compara hashes. As sessões criadas antes têm o token em
claro — sem esta conversão, todo app logado seria deslogado na
atualização (o portão faria hash do claro do header e não acharia o
claro gravado).

Convertendo o gravado, o header continua batendo:
    hash(claro do header) == hash(claro gravado no banco)

O tamanho identifica o formato: `secrets.token_urlsafe(32)` produz 43
caracteres; SHA-256 em hex produz 64. Token com 64 já é hash — a
migração é idempotente e pode rodar duas vezes sem dano.
"""
import hashlib


def migrate(cr, version):
    if not version:
        return
    for tabela in ("gz_clinica_paciente_sessao",
                   "gz_clinica_paciente_acesso"):
        cr.execute(
            "SELECT id, token FROM %s "
            "WHERE token IS NOT NULL AND length(token) != 64" % tabela)
        linhas = cr.fetchall()
        for rid, claro in linhas:
            cr.execute(
                "UPDATE %s SET token = %%s WHERE id = %%s" % tabela,
                (hashlib.sha256(claro.encode()).hexdigest(), rid))
        if linhas:
            cr.execute("SELECT 1")  # no-op para clareza do log
