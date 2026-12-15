# -*- coding: utf-8 -*-
"""Confere o pareamento token <-> CNPJ das empresas.

Rodar no odoo shell. Não altera nada: só lê e compara.

    docker cp diagnostico_focus.py convsul_odoo:/tmp/
    docker exec -i convsul_odoo odoo shell -d gzcon --no-http < /tmp/diagnostico_focus.py

O que procura: dois CNPJs usando o MESMO token. A Focus emite um token
por empresa cadastrada; reaproveitar o da matriz numa filial autentica
(200 no login) e falha na emissão com 403 — que é exatamente o sintoma.
"""
import hashlib

companies = env["res.company"].sudo().search([])
por_token = {}

print("")
print("%-34s %-20s %-12s %-10s %s" % (
    "EMPRESA", "CNPJ", "AMBIENTE", "IBGE", "TOKEN"))
print("-" * 100)

for c in companies:
    token = c.l10n_br_fiscal_api_token or ""
    if token:
        marca = "...%s (%s)" % (
            token[-4:], hashlib.sha256(token.encode()).hexdigest()[:6])
        por_token.setdefault(token, []).append(c.name)
    else:
        marca = "SEM TOKEN"
    print("%-34s %-20s %-12s %-10s %s" % (
        (c.name or "")[:34],
        c.vat or "SEM CNPJ",
        c.l10n_br_fiscal_environment or "-",
        c.l10n_br_city_ibge_code or "SEM IBGE",
        marca))

print("")
repetidos = {t: n for t, n in por_token.items() if len(n) > 1}
if repetidos:
    print("!! TOKEN COMPARTILHADO — esta é a causa provável do 403:")
    for token, nomes in repetidos.items():
        print("   ...%s usado por: %s" % (token[-4:], ", ".join(nomes)))
else:
    print("OK: cada empresa com token distinto.")

print("")
print("Faltando para emitir NFS-e:")
faltas = False
for c in companies:
    pend = []
    if not c.l10n_br_fiscal_api_token:
        pend.append("token")
    if not c.vat:
        pend.append("CNPJ")
    if not c.l10n_br_city_ibge_code:
        pend.append("código IBGE")
    if pend:
        faltas = True
        print("   %s: %s" % (c.name, ", ".join(pend)))
if not faltas:
    print("   nada — todas com token, CNPJ e IBGE.")
print("")
