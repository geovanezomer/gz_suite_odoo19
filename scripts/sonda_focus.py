# -*- coding: utf-8 -*-
"""Pergunta à Focus, empresa por empresa, se o par token+CNPJ vale.

SOMENTE LEITURA. Usa /nfes_recebidas, que é GET e não altera nada, mas
exercita a mesma autenticação e o mesmo pareamento que a emissão usa.
Nenhuma nota é emitida, consultada por ref ou cancelada.

A leitura do resultado:

  401  -> token recusado. Errado, ou de outro ambiente.
  403  -> token aceito, CNPJ recusado para ele. É o par que está trocado.
  "CNPJ nao autorizado" (400) -> token certo, CNPJ não habilitado na conta.
  OK   -> par válido. Se a emissão ainda falhar, o que falta é a
          habilitação do serviço NFS-e Nacional para aquele CNPJ.

Rodar:
    ssh convsul "docker exec -i convsul_odoo odoo shell -d gzcon --no-http --log-level=warn < /root/sonda_focus.py"
"""

def _digitos(v):
    return "".join(c for c in (v or "") if c.isdigit())


companies = env["res.company"].sudo().search([])

print("")
print("%-22s %-20s %-9s %s" % ("EMPRESA", "CNPJ", "TOKEN", "RESULTADO"))
print("-" * 100)

for c in companies:
    nome = (c.name or "")[:22]
    cnpj = _digitos(c.vat)
    token = c.l10n_br_fiscal_api_token or ""
    marca = "...%s" % token[-4:] if token else "SEM TOKEN"

    if not token or not cnpj:
        print("%-22s %-20s %-9s %s" % (
            nome, c.vat or "-", marca, "cadastro incompleto"))
        continue

    try:
        cliente = c._get_emissao_client()
        _lista, total, _v = cliente.listar_nfes_recebidas(cnpj)
        resultado = "OK — par valido (%s doc. na caixa)" % total
    except Exception as exc:
        texto = str(exc).replace("\n", " ")[:70]
        resultado = "FALHOU -> %s" % texto

    print("%-22s %-20s %-9s %s" % (nome, c.vat or "-", marca, resultado))

print("")
print("401 = token errado | 403 = par token/CNPJ trocado |")
print("'CNPJ nao autorizado' = CNPJ nao habilitado na conta da Focus")
print("")
