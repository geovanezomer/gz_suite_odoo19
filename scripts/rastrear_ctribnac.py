# -*- coding: utf-8 -*-
"""Onde ainda mora o codigo de tributacao errado.

cTribNac exige EXATAMENTE 6 digitos. '8630503' tem 7 e e um CNAE, nao um
codigo de tributacao nacional. A cadeia e:

    produto -> perfil fiscal -> service_code
            -> account.move.l10n_br_service_code  (STORE=TRUE)
            -> payload codigo_tributacao_nacional_iss

Como o campo da fatura e armazenado e so recalcula quando o PERFIL muda,
corrigir o perfil nao conserta fatura ja criada. Este script mostra o
valor em cada elo.

So leitura. Para corrigir, rode com GZ_CORRIGIR=1 e GZ_NOVO=042201.
"""
import os
import re

corrigir = os.environ.get("GZ_CORRIGIR") == "1"
novo = (os.environ.get("GZ_NOVO") or "").strip()

VALIDO = re.compile(r"^[0-9]{6}$")


def marca(valor):
    v = (valor or "").strip()
    if not v:
        return "VAZIO"
    return "%s  [%s digitos%s]" % (
        v, len(v), "" if VALIDO.match(v) else " -- NAO BATE COM [0-9]{6}")


print("")
print("=" * 96)
print("1. PERFIS FISCAIS  (a origem)")
print("=" * 96)
Perfil = env["l10n_br.fiscal.service.profile"].sudo() \
    if "l10n_br.fiscal.service.profile" in env else None
if Perfil is None:
    for nome in env.registry.models:
        if "fiscal" in nome and "profile" in nome:
            Perfil = env[nome].sudo()
            print("(modelo encontrado: %s)" % nome)
            break

perfis = Perfil.search([]) if Perfil is not None else []
if not perfis:
    print("Nenhum perfil fiscal cadastrado.")
for p in perfis:
    print("  id=%-4s %-34s service_code=%s" % (
        p.id, (p.name or "")[:34], marca(p.service_code)))
    for extra in ("cnae", "city_tax_code"):
        if extra in p._fields:
            print("       %-14s= %s" % (extra, p[extra] or "-"))
    print("       empresa       = %s" % (p.company_id.name
                                         if "company_id" in p._fields
                                         and p.company_id else "todas"))

print("")
print("=" * 96)
print("2. PRODUTOS LIGADOS A UM PERFIL")
print("=" * 96)
Produto = env["product.product"].sudo()
if "l10n_br_fiscal_profile_id" in Produto._fields:
    prods = Produto.search([("l10n_br_fiscal_profile_id", "!=", False)])
    for pr in prods:
        perfil = pr.l10n_br_fiscal_profile_id
        print("  %-40s -> perfil '%s' service_code=%s" % (
            (pr.display_name or "")[:40], perfil.name,
            marca(perfil.service_code)))
    if not prods:
        print("  Nenhum produto com perfil fiscal.")
else:
    print("  campo l10n_br_fiscal_profile_id ausente em product.product")

print("")
print("  Produto padrao da emissao rapida, por empresa:")
for c in env["res.company"].sudo().search([]):
    prod = c.gz_emissao_produto_id if "gz_emissao_produto_id" in c._fields \
        else False
    if not prod:
        print("    %-34s SEM PRODUTO PADRAO" % (c.name or "")[:34])
        continue
    perfil = prod.l10n_br_fiscal_profile_id \
        if "l10n_br_fiscal_profile_id" in prod._fields else False
    print("    %-34s %-26s perfil=%s code=%s" % (
        (c.name or "")[:34], (prod.name or "")[:26],
        perfil.name if perfil else "NENHUM",
        marca(perfil.service_code) if perfil else "-"))

print("")
print("=" * 96)
print("3. FATURAS RECENTES  (valor ja congelado no banco)")
print("=" * 96)
Move = env["account.move"].sudo()
if "l10n_br_service_code" in Move._fields:
    moves = Move.search([("move_type", "=", "out_invoice")],
                        order="id desc", limit=15)
    for m in moves:
        print("  %-16s %-11s %-26s %s" % (
            (m.name or "")[:16], str(m.invoice_date or "")[:11],
            (m.company_id.name or "")[:26],
            marca(m.l10n_br_service_code)))
else:
    print("  campo ausente em account.move")

print("")
print("=" * 96)
if not novo:
    print("Para corrigir, rode de novo com:")
    print("   -e GZ_CORRIGIR=1 -e GZ_NOVO=042201")
    print("Isso ajusta os PERFIS e as faturas ainda em RASCUNHO.")
    print("Fatura ja postada nao e tocada -- documento lancado nao se")
    print("reescreve por script.")
elif not VALIDO.match(novo):
    print("GZ_NOVO='%s' nao bate com [0-9]{6}. Nada foi feito." % novo)
elif not corrigir:
    print("GZ_NOVO=%s recebido, mas falta GZ_CORRIGIR=1. Nada gravado." % novo)
else:
    print("APLICANDO service_code = '%s'" % novo)
    for p in perfis:
        antigo = p.service_code
        if (antigo or "").strip() != novo:
            p.service_code = novo
            print("  perfil %-34s %s -> %s" % (
                (p.name or "")[:34], antigo or "vazio", novo))
    rascunhos = Move.search([("move_type", "=", "out_invoice"),
                             ("state", "=", "draft")])
    tocadas = 0
    for m in rascunhos:
        if (m.l10n_br_service_code or "").strip() != novo:
            m.l10n_br_service_code = novo
            tocadas += 1
    print("  faturas em rascunho ajustadas: %s" % tocadas)
    postadas = Move.search_count([
        ("move_type", "=", "out_invoice"), ("state", "=", "posted"),
        ("l10n_br_service_code", "!=", novo)])
    if postadas:
        print("  ATENCAO: %s faturas POSTADAS ainda com o codigo antigo."
              % postadas)
        print("  Elas nao foram alteradas. Se alguma precisar emitir,")
        print("  ajuste uma a uma pela tela, com registro do motivo.")
print("")
