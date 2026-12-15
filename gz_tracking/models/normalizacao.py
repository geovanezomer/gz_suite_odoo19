# -*- coding: utf-8 -*-
"""Normalização e hash dos dados do cliente para o Meta.

A qualidade da correspondência (Event Match Quality) depende de os dados
chegarem EXATAMENTE no formato que o Meta espera antes do SHA-256: e-mail
em minúsculas, telefone só com dígitos e com o código do país, nomes em
minúsculas, UF com duas letras. Um espaço sobrando e o hash não bate.
Ref.: developers.facebook.com/docs/marketing-api/conversions-api/parameters
"""
import hashlib
import re
import unicodedata

_SO_DIGITOS = re.compile(r"\D+")


def sha256(valor):
    return hashlib.sha256(valor.encode("utf-8")).hexdigest() if valor else None


def _sem_acento(texto):
    return "".join(c for c in unicodedata.normalize("NFKD", texto)
                   if not unicodedata.combining(c))


def email(valor):
    valor = (valor or "").strip().lower()
    return valor if "@" in valor else None


def telefone(valor, pais="BR"):
    """Só dígitos, com o código do país. No Brasil, 10 ou 11 dígitos
    (DDD + número) ganham o 55; zero de discagem à frente sai."""
    digitos = _SO_DIGITOS.sub("", valor or "").lstrip("0")
    if not digitos:
        return None
    if (pais or "BR").upper() == "BR" and len(digitos) in (10, 11):
        digitos = "55" + digitos
    return digitos if len(digitos) >= 8 else None


def texto(valor):
    """Nome e cidade: minúsculas, sem acento, sem espaços nem pontuação."""
    valor = _sem_acento((valor or "").strip().lower())
    valor = re.sub(r"[^a-z]", "", valor)
    return valor or None


def uf(valor):
    valor = texto(valor)
    return valor[:2] if valor else None


def cep(valor):
    return _SO_DIGITOS.sub("", valor or "") or None


def pais(valor):
    valor = (valor or "").strip().lower()
    return valor[:2] if len(valor) >= 2 else None


def nome_partes(nome_completo):
    partes = (nome_completo or "").split()
    if not partes:
        return None, None
    return partes[0], (partes[-1] if len(partes) > 1 else None)


def dados_cliente_meta(dados):
    """Dict de dados crus → `user_data` do Meta (com hash onde exigido).

    `dados`: email, telefone, nome, sobrenome, cidade, uf, cep, pais,
    external_id, ip, ua, fbp, fbc. Campos vazios não entram."""
    pais_iso = dados.get("pais") or "BR"
    saida = {}
    for chave, fn, meta in (
            ("email", email, "em"),
            ("nome", texto, "fn"),
            ("sobrenome", texto, "ln"),
            ("cidade", texto, "ct"),
            ("uf", uf, "st"),
            ("cep", cep, "zp"),
            ("pais", pais, "country"),
            ("external_id", lambda v: str(v).strip() if v else None, "external_id")):
        valor = fn(dados.get(chave))
        if valor:
            saida[meta] = [sha256(valor)]
    fone = telefone(dados.get("telefone"), pais_iso)
    if fone:
        saida["ph"] = [sha256(fone)]
    # Estes vão SEM hash, por especificação do Meta.
    for chave, meta in (("ip", "client_ip_address"), ("ua", "client_user_agent"),
                        ("fbp", "fbp"), ("fbc", "fbc")):
        if dados.get(chave):
            saida[meta] = dados[chave]
    return saida


def dados_cliente_google(dados):
    """`user_data` das conversões otimizadas do Google (via GTM):
    e-mail e telefone normalizados, sem hash — o GTM faz o hash."""
    saida = {}
    if email(dados.get("email")):
        saida["email"] = email(dados.get("email"))
    fone = telefone(dados.get("telefone"), dados.get("pais") or "BR")
    if fone:
        saida["phone_number"] = "+" + fone
    endereco = {k: v for k, v in (
        ("first_name", (dados.get("nome") or "").strip().lower()),
        ("last_name", (dados.get("sobrenome") or "").strip().lower()),
        ("city", (dados.get("cidade") or "").strip().lower()),
        ("postal_code", cep(dados.get("cep")) or ""),
        ("country", (dados.get("pais") or "").strip().upper()[:2]),
    ) if v}
    if endereco:
        saida["address"] = endereco
    return saida
