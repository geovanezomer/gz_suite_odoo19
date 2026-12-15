# -*- coding: utf-8 -*-
"""Bate no endpoint de EMISSAO, sem emitir.

As sondas anteriores testaram /nfes_recebidas, que e recepcao de NF-e.
Recepcao e emissao de NFS-e sao liberacoes SEPARADAS na Focus, e a
primeira passar nao diz nada sobre a segunda. Esta sonda vai no /nfsen,
que e o endpoint que a emissao usa.

O metodo e GET com uma ref que nao existe. Consultar nota inexistente
nao cria, nao altera e nao cancela nada. O que interessa e o CODIGO da
resposta:

  404  -> o token TEM acesso ao servico nfsen. A rota respondeu e so
          nao achou a ref. Se a emissao ainda der 403, o problema e do
          CNPJ especifico, nao da conta.
  403  -> o token NAO tem o servico nfsen liberado. E a causa do erro.
  401  -> token recusado (nao deve acontecer, ja testamos).

Tambem tenta /empresas/<cnpj>, que devolve a configuracao da empresa
quando o token e o da CONTA. Com token de empresa da 401, e isso e
esperado -- nao e defeito.

Rodar:
    ssh convsul "docker exec -i convsul_odoo odoo shell -d gzcon --no-http --log-level=warn < /root/sonda_nfsen.py"
"""
import json

import requests


def _digitos(v):
    return "".join(c for c in (v or "") if c.isdigit())


def _resumo(resp):
    try:
        corpo = resp.json()
        if isinstance(corpo, dict):
            partes = []
            for chave in ("codigo", "mensagem", "erro"):
                if corpo.get(chave):
                    partes.append("%s=%s" % (chave, corpo[chave]))
            if partes:
                return " | ".join(partes)
        return json.dumps(corpo)[:90]
    except ValueError:
        return (resp.text or "")[:90].replace("\n", " ")


companies = env["res.company"].sudo().search([])

print("")
print("SONDA DO ENDPOINT DE EMISSAO (/nfsen) -- somente leitura")
print("=" * 100)

for c in companies:
    cnpj = _digitos(c.vat)
    token = c.l10n_br_fiscal_api_token or ""
    if not token or not cnpj:
        print("%-20s cadastro incompleto" % (c.name or "")[:20])
        continue

    cliente = c._get_emissao_client()
    base = cliente.base_url
    auth = (token, "")
    cab = {"Content-Type": "application/json"}

    print("")
    print("%s  |  CNPJ %s  |  token ...%s  |  %s"
          % ((c.name or "")[:34], c.vat, token[-4:], base))

    ref = "gz-sonda-%s" % cnpj
    try:
        r = requests.get("%s/nfsen/%s" % (base, ref), auth=auth,
                         headers=cab, timeout=20)
        veredito = {
            404: "SERVICO LIBERADO (ref inexistente, como esperado)",
            403: "SERVICO NAO LIBERADO PARA ESTE TOKEN  <-- causa do erro",
            401: "TOKEN RECUSADO",
        }.get(r.status_code, "resposta inesperada")
        print("   GET /nfsen/<ref>   -> HTTP %s  %s" % (r.status_code, veredito))
        print("      %s" % _resumo(r))
    except Exception as exc:
        print("   GET /nfsen/<ref>   -> falha de rede: %s" % str(exc)[:70])

    try:
        r = requests.get("%s/empresas/%s" % (base, cnpj), auth=auth,
                         headers=cab, timeout=20)
        print("   GET /empresas/<cnpj> -> HTTP %s" % r.status_code)
        if r.status_code == 200:
            try:
                d = r.json()
                if isinstance(d, list) and d:
                    d = d[0]
                for chave in sorted(d):
                    if "habilita" in chave or "nfse" in chave.lower():
                        print("      %s = %s" % (chave, d[chave]))
            except ValueError:
                pass
        else:
            print("      (401 aqui e normal com token de empresa)")
    except Exception as exc:
        print("   GET /empresas/<cnpj> -> falha de rede: %s" % str(exc)[:70])

print("")
print("=" * 100)
print("Se TODAS derem 404 no /nfsen, a conta tem o servico e o bloqueio")
print("e por CNPJ -- ai e a habilitacao individual no painel da Focus.")
print("")
