# -*- coding: utf-8 -*-
"""Confere o codigo IBGE gravado em cada empresa contra o municipio dela.

O codigo IBGE da empresa vira `codigo_municipio_emissora` na DPS. O
Ambiente Nacional usa esse municipio para procurar o CNPJ no CNC NFS-e
DAQUELE municipio. Codigo errado => "CNPJ do emitente nao autorizado",
mesmo com token, certificado e habilitacao perfeitos.

Por padrao so LE e compara. Para gravar a correcao, rode com o
ambiente GZ_CORRIGIR=1:

    docker exec -e GZ_CORRIGIR=1 -i convsul_odoo odoo shell ...
"""
import os

corrigir = os.environ.get("GZ_CORRIGIR") == "1"

City = env["res.city"].sudo()
companies = env["res.company"].sudo().search([])

print("")
print("%-34s %-20s %-9s %-22s %s" % (
    "EMPRESA", "CNPJ", "IBGE", "MUNICIPIO DESSE IBGE", "CIDADE NO CADASTRO"))
print("-" * 118)

divergentes = []
for c in companies:
    ibge = (c.l10n_br_city_ibge_code or "").strip()
    cidade_cadastro = (c.city or "").strip()
    municipio = City.search([("ibge_code", "=", ibge)], limit=1) if ibge else City

    nome_ibge = municipio.name if municipio else "(IBGE desconhecido)"
    print("%-34s %-20s %-9s %-22s %s" % (
        (c.name or "")[:34], c.vat or "-", ibge or "VAZIO",
        nome_ibge[:22], cidade_cadastro or "-"))

    if not ibge or not cidade_cadastro or not municipio:
        continue
    a = nome_ibge.lower().replace("-", " ").strip()
    b = cidade_cadastro.lower().replace("-", " ").strip()
    if a != b:
        divergentes.append((c, ibge, nome_ibge, cidade_cadastro))

print("")
if not divergentes:
    print("Nenhuma divergencia: o IBGE de cada empresa bate com a cidade.")
else:
    print("DIVERGENCIAS -- o IBGE nao corresponde a cidade do cadastro:")
    print("=" * 118)
    for c, ibge, nome_ibge, cidade in divergentes:
        certo = City.search([("name", "=ilike", cidade)], limit=1)
        print("")
        print("  %s (%s)" % (c.name, c.vat))
        print("    cidade no cadastro : %s" % cidade)
        print("    IBGE gravado       : %s  -> %s" % (ibge, nome_ibge))
        if certo:
            print("    IBGE correto seria : %s  -> %s"
                  % (certo.ibge_code, certo.name))
            if corrigir:
                c.write({"l10n_br_city_ibge_code": certo.ibge_code,
                         "city_id": certo.id,
                         "state_id": certo.state_id.id})
                print("    >> CORRIGIDO")
            else:
                print("    >> simulacao. GZ_CORRIGIR=1 para gravar.")
        else:
            print("    nao achei '%s' em res.city -- confira a grafia" % cidade)

print("")
if divergentes and not corrigir:
    print("Nada foi gravado. Confira a tabela acima antes de corrigir.")
print("")
