# -*- coding: utf-8 -*-
"""Bateria completa contra a Focus para um par CNPJ + token.

Uso:
    python3 bateria_focus.py <CNPJ> <TOKEN>

Nao depende do Odoo. Roda com qualquer python3 que tenha requests.

O QUE E SEGURO E O QUE NAO E
----------------------------
Os testes 1 a 5 sao GET: nao criam, nao alteram, nao cancelam nada.

Os testes 6 a 8 sao POST no endpoint de emissao. Eles existem porque
NENHUM GET carrega o cnpj_prestador -- e o 403 que voce recebe fala
justamente do CNPJ no corpo. Sem POST nao ha como isolar.

Para nao emitir nota, o corpo vai com codigo_municipio_emissora = 9999999,
que nao existe. Duas saidas possiveis:

  403 -> a autorizacao e checada ANTES da validacao. O CNPJ nao esta
         liberado para aquele endpoint. E a resposta que procuramos.
  422 / 400 com erro de municipio -> o CNPJ ESTA liberado; a Focus
         chegou a validar o corpo. O problema e outro.

Em nenhum dos dois casos nasce documento fiscal valido. O risco residual
e a Focus repassar ao Ambiente Nacional sem validar: ali a nota seria
REJEITADA por municipio inexistente, consumindo a referencia. Rejeitada
nao e emitida, e a ref leva marca de sonda com data e hora.

Se preferir nao correr nem esse risco, rode so ate o teste 5 com:
    python3 bateria_focus.py <CNPJ> <TOKEN> --sem-post
"""
import json
import sys
import time

import requests

PROD = "https://api.focusnfe.com.br/v2"
HOMOL = "https://homologacao.focusnfe.com.br/v2"


def mostrar(titulo, resp, esperado=""):
    print("")
    print("-" * 78)
    print(titulo)
    if esperado:
        print("esperado: %s" % esperado)
    print("HTTP %s" % resp.status_code)
    try:
        corpo = resp.json()
        texto = json.dumps(corpo, indent=2, ensure_ascii=False)
    except ValueError:
        texto = resp.text or "(vazio)"
    print(texto[:1400])


def payload_sonda(cnpj):
    """Corpo completo, com municipio impossivel. Nao vira nota."""
    return {
        "data_emissao": time.strftime("%Y-%m-%dT%H:%M:%S-03:00"),
        "data_competencia": time.strftime("%Y-%m-%d"),
        "codigo_municipio_emissora": 9999999,
        "cnpj_prestador": cnpj,
        "codigo_opcao_simples_nacional": "3",
        "regime_tributario_simples_nacional": "1",
        "razao_social_tomador": "SONDA DIAGNOSTICO NAO EMITIR",
        "cpf_tomador": "00000000191",
        "codigo_municipio_tomador": 9999999,
        "codigo_municipio_prestacao": 9999999,
        "codigo_tributacao_nacional_iss": "8630503",
        "descricao_servico": "SONDA DE DIAGNOSTICO - NAO EMITIR",
        "valor_servico": 0.01,
        "tributacao_iss": 1,
        "tipo_retencao_iss": 1,
    }


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sem_post = "--sem-post" in sys.argv
    if len(args) < 2:
        print("uso: python3 bateria_focus.py <CNPJ> <TOKEN> [--sem-post]")
        return

    cnpj = "".join(c for c in args[0] if c.isdigit())
    token = args[1]
    auth = (token, "")
    cab = {"Content-Type": "application/json"}
    ref = "gz-sonda-%s" % time.strftime("%Y%m%d%H%M%S")

    print("=" * 78)
    print("BATERIA FOCUS  |  CNPJ %s  |  token ...%s" % (cnpj, token[-4:]))
    print("ref das sondas de POST: %s" % ref)
    print("=" * 78)

    # 1 -- a conta. Com token de empresa, 401 e o normal.
    mostrar("1. GET /empresas  (nivel conta)",
            requests.get("%s/empresas" % PROD, auth=auth, headers=cab,
                         timeout=25),
            "401 com token de empresa; 200 traria habilita_nfsen_producao")

    # 2 -- a ficha do proprio CNPJ.
    mostrar("2. GET /empresas/%s" % cnpj,
            requests.get("%s/empresas/%s" % (PROD, cnpj), auth=auth,
                         headers=cab, timeout=25),
            "200 mostraria as habilitacoes deste CNPJ")

    # 3 -- o servico nacional responde a este token?
    mostrar("3. GET /nfsen/<ref inexistente>   [NACIONAL]",
            requests.get("%s/nfsen/gz-nao-existe" % PROD, auth=auth,
                         headers=cab, timeout=25),
            "404 = rota alcancavel; 403 = servico bloqueado")

    # 4 -- e o municipal?
    mostrar("4. GET /nfse/<ref inexistente>    [MUNICIPAL]",
            requests.get("%s/nfse/gz-nao-existe" % PROD, auth=auth,
                         headers=cab, timeout=25),
            "compare com o teste 3")

    # 5 -- token e mesmo de producao?
    mostrar("5. GET /nfsen em HOMOLOGACAO",
            requests.get("%s/nfsen/gz-nao-existe" % HOMOL, auth=auth,
                         headers=cab, timeout=25),
            "401 confirma que este token e de PRODUCAO")

    if sem_post:
        print("")
        print("--sem-post: parando aqui. Os testes 6 a 8 sao os unicos")
        print("que carregam o cnpj_prestador e isolam o 403.")
        return

    corpo = payload_sonda(cnpj)

    # 6 -- O TESTE DECISIVO: nacional, com o CNPJ no corpo.
    mostrar("6. POST /nfsen  [NACIONAL]  -- municipio invalido de proposito",
            requests.post("%s/nfsen" % PROD, params={"ref": ref + "-n"},
                          auth=auth, headers=cab, data=json.dumps(corpo),
                          timeout=40),
            "403 = CNPJ nao autorizado no NACIONAL | "
            "422/400 de municipio = CNPJ autorizado")

    # 7 -- o mesmo no municipal. A comparacao e o achado.
    mostrar("7. POST /nfse   [MUNICIPAL] -- municipio invalido de proposito",
            requests.post("%s/nfse" % PROD, params={"ref": ref + "-m"},
                          auth=auth, headers=cab, data=json.dumps(corpo),
                          timeout=40),
            "se este der 422 e o 6 der 403, o CNPJ so tem o MUNICIPAL")

    # 8 -- confirma que o 403 acompanha o CNPJ, e nao a rota.
    outro = dict(corpo, cnpj_prestador="00000000000191")
    mostrar("8. POST /nfsen com CNPJ alheio",
            requests.post("%s/nfsen" % PROD, params={"ref": ref + "-x"},
                          auth=auth, headers=cab, data=json.dumps(outro),
                          timeout=40),
            "403 aqui e esperado; serve de controle para ler o teste 6")

    print("")
    print("=" * 78)
    print("LEITURA")
    print("  6=403 e 7=403  -> CNPJ sem emissao de NFS-e nesta conta.")
    print("                    E liberacao a pedir a Focus.")
    print("  6=403 e 7=422  -> CNPJ so tem NFS-e MUNICIPAL. O modulo manda")
    print("                    nacional=True fixo -- o defeito e nosso.")
    print("  6=422          -> CNPJ autorizado no nacional. O 403 da")
    print("                    emissao real vem de outra coisa no corpo.")
    print("=" * 78)


main()
