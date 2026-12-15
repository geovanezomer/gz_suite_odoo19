# -*- coding: utf-8 -*-
"""Consulta de CNPJ na BrasilAPI.

Por que este arquivo é código puro
----------------------------------
A normalização não depende do Odoo: recebe o JSON da API e devolve um
dicionário. Isso permite testá-la contra a resposta real de um CNPJ
conhecido, sem instância — e foi assim que os três detalhes abaixo
apareceram antes de virar defeito.

O que a resposta real ensinou
-----------------------------
Verificado contra o CNPJ 08.336.783/0001-90 (CELESC Distribuição) em
08/08/2026:

**1. ``logradouro`` não inclui o tipo.** Vem ``"ITAMARATI"``, e
``"AVENIDA"`` chega separado em ``descricao_tipo_de_logradouro``. Gravar
só o primeiro produz "Rua? Avenida?" no endereço da nota fiscal, e a
prefeitura rejeita endereço incompleto.

**2. ``cnae_fiscal`` é inteiro**, não string formatada: ``3514000``, que
corresponde a ``3514-0/00``. Concatenar direto produziria um CNAE que não
existe.

**3. ``situacao_cadastral`` é código**, não texto: ``2`` para ativa. A
descrição vem em campo separado. Comparar com a string ``"ATIVA"`` daria
sempre falso.

Duas ausências que importam
---------------------------
A API **não traz inscrição municipal nem estadual**. Para NFS-e, alguns
municípios exigem a inscrição municipal do tomador — então a consulta
reduz a digitação, não elimina. O campo continua sendo preenchido à mão
quando o município cobra.

E o ``qsa`` (quadro societário) vem com nome e CPF parcial dos sócios —
ocupando, na resposta real, a maior parte do payload. **Não gravamos nada
disso**: é dado pessoal de terceiro, não é necessário para faturar, e
guardar o que não se precisa é o oposto do que a LGPD pede.

Pela mesma razão, **a resposta crua nunca vai para o log**. Os dois
``_logger`` desta integração registram apenas o CNPJ consultado e a
mensagem de erro. Um ``_logger.debug(resposta.text)`` colocado numa
depuração futura despejaria nome e CPF parcial de nove pessoas no arquivo
de log — que costuma ter retenção maior e acesso mais amplo que o banco.
"""
import logging
import re

import requests

_logger = logging.getLogger(__name__)

URL = "https://brasilapi.com.br/api/cnpj/v1/%s"
TIMEOUT = 15

# Códigos de situação cadastral da Receita Federal. A API devolve o número
# em ``situacao_cadastral`` e a descrição em campo separado.
SITUACOES = {
    1: ("nula", "Nula"),
    2: ("ativa", "Ativa"),
    3: ("suspensa", "Suspensa"),
    4: ("inapta", "Inapta"),
    8: ("baixada", "Baixada"),
}

# Situações em que faturar ou pagar tem consequência: sem inscrição ativa,
# o crédito fiscal pode ser glosado e a nota pode ser recusada.
SITUACOES_DE_RISCO = ("nula", "suspensa", "inapta", "baixada")


class CnpjIndisponivel(Exception):
    """A consulta não pôde ser concluída.

    Exceção própria para o chamador distinguir "não achei" de "não deu
    para perguntar". A primeira é resposta; a segunda é falha de
    infraestrutura, e tratar as duas igual faria o operador achar que um
    CNPJ válido não existe.
    """


def digitos(valor):
    return re.sub(r"\D", "", str(valor or ""))


def formatar_cnae(codigo):
    """``3514000`` → ``3514-0/00``."""
    bruto = digitos(codigo)
    if len(bruto) != 7:
        return bruto or ""
    return "%s-%s/%s" % (bruto[:4], bruto[4], bruto[5:])


def formatar_cep(valor):
    bruto = digitos(valor)
    return "%s-%s" % (bruto[:5], bruto[5:]) if len(bruto) == 8 else bruto


def formatar_telefone(valor):
    """``4832315000`` → ``(48) 3231-5000``.

    A API entrega DDD e número colados, sem separador nenhum.
    """
    bruto = digitos(valor)
    if len(bruto) == 11:
        return "(%s) %s-%s" % (bruto[:2], bruto[2:7], bruto[7:])
    if len(bruto) == 10:
        return "(%s) %s-%s" % (bruto[:2], bruto[2:6], bruto[6:])
    return bruto


def consultar(cnpj, timeout=TIMEOUT):
    """Consulta o CNPJ e devolve o JSON cru.

    Levanta ``CnpjIndisponivel`` em qualquer falha, com mensagem que
    distingue os casos que o operador precisa distinguir.
    """
    bruto = digitos(cnpj)
    if len(bruto) != 14:
        raise CnpjIndisponivel(
            "CNPJ inválido: %s dígitos, esperados 14." % len(bruto))

    try:
        resposta = requests.get(URL % bruto, timeout=timeout)
    except requests.Timeout:
        raise CnpjIndisponivel(
            "A consulta demorou mais de %s segundos. Tente de novo ou "
            "preencha o cadastro à mão." % timeout)
    except requests.RequestException as exc:
        raise CnpjIndisponivel(
            "Não foi possível alcançar o serviço de consulta: %s"
            % str(exc)[:200])

    if resposta.status_code == 404:
        raise CnpjIndisponivel(
            "CNPJ %s não encontrado na base da Receita Federal. Confira "
            "os dígitos." % bruto)
    if resposta.status_code == 429:
        raise CnpjIndisponivel(
            "Muitas consultas em pouco tempo — o serviço é gratuito e tem "
            "limite. Aguarde um minuto.")
    if resposta.status_code >= 400:
        raise CnpjIndisponivel(
            "O serviço de consulta respondeu com erro %s."
            % resposta.status_code)

    try:
        return resposta.json()
    except ValueError:
        raise CnpjIndisponivel(
            "O serviço devolveu uma resposta que não é JSON.")


def normalizar(dados):
    """Traduz a resposta da API para campos utilizáveis.

    Devolve dicionário com três blocos: ``cadastro`` (o que vai para
    res.partner), ``fiscal`` (situação, CNAE, regime) e ``avisos``.
    """
    if not dados:
        return {}

    # O tipo do logradouro vem separado — ver docstring do módulo.
    tipo = (dados.get("descricao_tipo_de_logradouro") or "").strip()
    via = (dados.get("logradouro") or "").strip()
    rua = ("%s %s" % (tipo, via)).strip() if tipo else via

    codigo_situacao = dados.get("situacao_cadastral")
    situacao, situacao_rotulo = SITUACOES.get(
        codigo_situacao,
        ("desconhecida", dados.get("descricao_situacao_cadastral") or ""))

    # Regime tributário do ano mais recente informado. Importa para saber
    # se há retenção na fonte: prestador do Simples tem tratamento
    # diferente de quem apura pelo Lucro Real ou Presumido.
    regimes = dados.get("regime_tributario") or []
    regime = ""
    if regimes:
        mais_recente = max(regimes, key=lambda r: r.get("ano") or 0)
        regime = (mais_recente.get("forma_de_tributacao") or "").strip()

    cadastro = {
        "name": (dados.get("razao_social") or "").strip(),
        "street": rua,
        "street2": (dados.get("complemento") or "").strip(),
        "zip": formatar_cep(dados.get("cep")),
        "city": (dados.get("municipio") or "").strip().title(),
        "phone": formatar_telefone(dados.get("ddd_telefone_1")),
        "email": (dados.get("email") or "").strip().lower(),
        "is_company": True,
    }
    # Nome fantasia igual à razão social não é nome fantasia — é a API
    # repetindo o campo. Preencher assim polui a tela sem informar nada.
    fantasia = (dados.get("nome_fantasia") or "").strip()
    if fantasia and fantasia.upper() != cadastro["name"].upper():
        cadastro["gz_nome_fantasia"] = fantasia

    numero = (dados.get("numero") or "").strip()
    bairro = (dados.get("bairro") or "").strip().title()

    # CNAEs secundários e capital social vinham na resposta e eram
    # descartados. Trazidos depois de estudar o l10n_br_cnpj_search da
    # OCA, que os guarda: o secundário mostra o que a empresa também pode
    # fazer, e explica nota de fornecedor que foge da atividade principal.
    secundarios = []
    for item in (dados.get("cnaes_secundarios") or []):
        codigo = formatar_cnae(item.get("codigo"))
        if not codigo:
            continue
        descricao = (item.get("descricao") or "").strip()
        secundarios.append(
            "%s — %s" % (codigo, descricao) if descricao else codigo)

    fiscal = {
        "gz_cnae_secundarios": "\n".join(secundarios),
        "gz_capital_social": float(dados.get("capital_social") or 0),
        "gz_cnpj_situacao": situacao,
        "gz_cnpj_situacao_data": dados.get("data_situacao_cadastral") or False,
        "gz_cnpj_situacao_motivo": (
            dados.get("descricao_motivo_situacao_cadastral") or "").strip(),
        "gz_cnae": formatar_cnae(dados.get("cnae_fiscal")),
        "gz_cnae_descricao": (
            dados.get("cnae_fiscal_descricao") or "").strip(),
        "gz_natureza_juridica": (
            dados.get("natureza_juridica") or "").strip(),
        "gz_porte": (dados.get("porte") or "").strip(),
        "gz_regime_tributario": regime,
        "gz_matriz_filial": (
            dados.get("descricao_identificador_matriz_filial") or "").strip(),
    }

    avisos = []
    if situacao in SITUACOES_DE_RISCO:
        avisos.append(
            "SITUAÇÃO CADASTRAL %s. Motivo: %s. Emitir nota contra CNPJ "
            "sem inscrição ativa pode ser recusado, e crédito fiscal de "
            "fornecedor nessa situação pode ser glosado."
            % (situacao_rotulo.upper(),
               fiscal["gz_cnpj_situacao_motivo"] or "não informado"))
    if not numero:
        avisos.append(
            "A Receita não informou o número do endereço. Confira antes de "
            "emitir nota — endereço incompleto é motivo de rejeição.")
    if dados.get("opcao_pelo_simples"):
        avisos.append(
            "Optante pelo Simples Nacional. Verifique o tratamento de "
            "retenção na fonte, que difere de quem apura por Lucro Real "
            "ou Presumido.")

    return {
        "cnpj": digitos(dados.get("cnpj")),
        "cadastro": cadastro,
        "numero": numero,
        "bairro": bairro,
        "uf": (dados.get("uf") or "").strip().upper(),
        "codigo_ibge": dados.get("codigo_municipio_ibge") or 0,
        "fiscal": fiscal,
        "situacao": situacao,
        "situacao_rotulo": situacao_rotulo,
        "avisos": avisos,
        # Deliberadamente ausente: 'qsa' (nome e CPF parcial dos sócios).
        # Dado pessoal de terceiro, não necessário para faturar. Guardar o
        # que não se precisa é o oposto do que a LGPD pede.
    }
