# -*- coding: utf-8 -*-
"""Quem ja emitiu NFS-e, quando, e em que ambiente. SOMENTE LEITURA.

Responde a pergunta que muda o rumo: o CNPJ que hoje da 403 chegou a
emitir em PRODUCAO alguma vez, ou o sucesso anterior foi em homologacao?

Se nunca emitiu em producao, nao ha regressao a investigar -- falta
habilitacao. Se emitiu, algo deixou de valer e ai a busca e outra.

Rodar:
    ssh convsul "docker exec -i convsul_odoo odoo shell -d gzcon --no-http --log-level=warn < /root/historico_nfse.py"
"""
Move = env["account.move"].sudo()

campos = Move._fields
if "l10n_br_fiscal_state" not in campos:
    print("Modulo de emissao fiscal ausente nesta base.")
else:
    moves = Move.search(
        [("l10n_br_fiscal_state", "!=", False)],
        order="invoice_date desc, id desc", limit=200)

    print("")
    print("NOTAS COM ESTADO FISCAL REGISTRADO: %s" % len(moves))
    print("=" * 104)
    print("%-26s %-16s %-12s %-11s %-9s %s" % (
        "EMPRESA", "FATURA", "ESTADO", "DATA", "NUMERO", "REF"))
    print("-" * 104)

    por_empresa = {}
    for m in moves:
        emp = m.company_id
        estado = m.l10n_br_fiscal_state or ""
        numero = (m.l10n_br_fiscal_number or "") if \
            "l10n_br_fiscal_number" in campos else ""
        ref = (m.l10n_br_fiscal_ref or "") if \
            "l10n_br_fiscal_ref" in campos else ""
        print("%-26s %-16s %-12s %-11s %-9s %s" % (
            (emp.name or "")[:26], (m.name or "")[:16], estado[:12],
            str(m.invoice_date or "")[:11], numero[:9], ref[:28]))

        chave = (emp.name, emp.vat)
        d = por_empresa.setdefault(chave, {})
        d[estado] = d.get(estado, 0) + 1

    print("")
    print("RESUMO POR EMPRESA")
    print("=" * 104)
    for (nome, vat), contagem in por_empresa.items():
        autorizadas = contagem.get("authorized", 0) + contagem.get("autorizado", 0)
        print("%-34s %-20s autorizadas=%-4s  outros: %s" % (
            (nome or "")[:34], vat or "-", autorizadas,
            ", ".join("%s=%s" % (k, v) for k, v in sorted(contagem.items())
                      if k not in ("authorized", "autorizado")) or "-"))

    print("")
    print("Empresas SEM nenhuma nota autorizada nunca:")
    todas = env["res.company"].sudo().search([])
    algum = False
    for c in todas:
        cont = por_empresa.get((c.name, c.vat), {})
        if not (cont.get("authorized") or cont.get("autorizado")):
            algum = True
            print("   %s (%s)" % (c.name, c.vat))
    if not algum:
        print("   nenhuma -- todas ja emitiram ao menos uma.")
    print("")
