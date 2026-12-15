# -*- coding: utf-8 -*-
"""Monta o payload que a emissao enviaria e imprime. NAO envia.

Chama _prepare_nfse_payload() sobre faturas que ja falharam. Nenhuma
requisicao HTTP e feita: so a montagem local do corpo. Serve para
confirmar qual CNPJ esta de fato indo como emitente e com que token ele
seria enviado.

Rodar:
    ssh convsul "docker exec -i convsul_odoo odoo shell -d gzcon --no-http --log-level=warn < /root/sonda_payload.py"
"""
import json

Registro = env["gz.emissao.registro"].sudo()
registros = Registro.search([("situacao", "=", "erro")], limit=3)

if not registros:
    registros = Registro.search([("move_id", "!=", False)], limit=3)

if not registros:
    print("")
    print("Nenhum registro de emissao rapida com fatura. Rode depois de")
    print("uma tentativa, ou aponte um account.move manualmente.")
else:
    for reg in registros:
        move = reg.move_id
        empresa = move.company_id if move else reg.company_id
        token = empresa.l10n_br_fiscal_api_token or ""

        print("")
        print("=" * 88)
        print("registro %s | %s | R$ %.2f | %s"
              % (reg.id, reg.create_date, reg.valor, reg.situacao))
        print("empresa do LINK    : %s (%s)"
              % (reg.company_id.name, reg.company_id.vat))
        print("empresa da FATURA  : %s (%s)"
              % (empresa.name, empresa.vat))
        print("token que seria usado: ...%s | ambiente %s"
              % (token[-4:] if token else "SEM", empresa.l10n_br_fiscal_environment))
        if reg.company_id != empresa:
            print("!! ATENCAO: link e fatura em empresas DIFERENTES")
        if reg.mensagem_erro:
            print("erro gravado       : %s" % reg.mensagem_erro[:160])

        if not move:
            print("sem fatura vinculada")
            continue

        try:
            payload = move.sudo()._prepare_nfse_payload()
        except Exception as exc:
            print("payload NAO montou : %s" % str(exc)[:160])
            continue

        print("-" * 88)
        print("cnpj_prestador             : %s" % payload.get("cnpj_prestador"))
        print("codigo_municipio_emissora  : %s"
              % payload.get("codigo_municipio_emissora"))
        print("-" * 88)
        print(json.dumps(payload, indent=2, ensure_ascii=False)[:2200])

print("")
