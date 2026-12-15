# -*- coding: utf-8 -*-
"""O contato do associado — funções puras (obra 0811, lote N1a; ENG-CONTATO §2.2).

Sem modelo, sem `env`: a comparação do celular e a forma de gravá-lo, as mesmas para o núcleo
(`contato_troca.py`, a trava do `res.partner.write`), a adesão e a área. `chave_celular` mora aqui
desde a obra 0811 (era de `gz_clinica_adesao/models/rotinas.py`, que passa a importar daqui).
"""
import re

#: e-mail como o Odoo aceita no `mail.mail` — a ÚNICA validação de e-mail do módulo (o
#: `codigo_dois_canais` importa daqui)
_EMAIL_RE = re.compile(r"^[^@\s,;<>\"']+@[^@\s,;<>\"']+\.[^@\s,;<>\"'.]{2,}$")


def so_digitos(texto):
    return re.sub(r"\D", "", str(texto or ""))


def chave_celular(numero):
    """O celular para comparar: DDI 55 + DDD + os 8 últimos dígitos.

    O WhatsApp entrega alguns números brasileiros sem o nono dígito (554899881004 é o mesmo
    celular que 5548999881004); fora do Brasil, os dígitos como vieram. Vazio: ""."""
    digitos = so_digitos(numero)
    if digitos.startswith("00"):
        digitos = digitos[2:]
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    if digitos.startswith("55") and len(digitos) in (12, 13):
        return "55" + digitos[2:4] + digitos[-8:]
    return digitos


def celular_valido(valor):
    """Os 11 dígitos (DDD + 9 + 8) do celular brasileiro digitado com ou sem o 55, ou "".

    Fixo (DDD + 8 dígitos), número sem o nono dígito, estrangeiro ou texto: "" — o código da troca
    só chega em celular com WhatsApp, e o cadastro grava o número inteiro."""
    digitos = so_digitos(valor)
    if digitos.startswith("00"):
        digitos = digitos[2:]
    if digitos.startswith("55") and len(digitos) == 13:
        digitos = digitos[2:]
    if len(digitos) != 11 or digitos[2] != "9" or digitos[0] == "0":
        return ""
    return digitos


def fixo_valido(valor):
    """Os 10 dígitos (DDD + 8, começando por 2 a 5) do telefone FIXO brasileiro digitado com ou sem
    o 55, ou "" (conselho V3, BUG-02: o titular que só tem fixo)."""
    digitos = so_digitos(valor)
    if digitos.startswith("00"):
        digitos = digitos[2:]
    if digitos.startswith("55") and len(digitos) == 12:
        digitos = digitos[2:]
    if len(digitos) != 10 or digitos[0] == "0" or digitos[2] not in "2345":
        return ""
    return digitos


def fixo_formatado(numero):
    """"+55 48 3433-1234" (o formato do cadastro); fora do formato: "" ."""
    digitos = fixo_valido(numero)
    return "+55 %s %s-%s" % (digitos[:2], digitos[2:6], digitos[6:]) if digitos else ""


def celular_formatado(numero):
    """"+55 48 99999-0000" (o formato do cadastro, o mesmo do `_gz_celular_formatado` da adesão);
    fora do formato: os dígitos como vieram; vazio: ""."""
    digitos = celular_valido(numero)
    if not digitos:
        return so_digitos(numero)
    return "+55 %s %s-%s" % (digitos[:2], digitos[2:7], digitos[7:])


def celular_para_tela(numero):
    """"(48) 99999-0000" — como a equipe lê (D-V8: inteiro, sem o 55)."""
    digitos = celular_valido(numero)
    if not digitos:
        return so_digitos(numero)
    return "(%s) %s-%s" % (digitos[:2], digitos[2:7], digitos[7:])


def email_normalizado(valor):
    """O e-mail para COMPARAR: sem espaço nas pontas e minúsculo ("" se vazio)."""
    return (valor or "").strip().lower()


def email_valido(valor):
    """O e-mail normalizado, se tem a forma de um e-mail; senão ""."""
    email = email_normalizado(valor)
    return email if email and len(email) <= 254 and _EMAIL_RE.match(email) else ""


def primeiro_nome(nome):
    """Só o primeiro nome, sem o que não for letra (a mensagem não leva o nome inteiro)."""
    for parte in (nome or "").split():
        limpo = "".join(c for c in parte if c.isalpha() or c in "-'")
        if limpo:
            return limpo[:40]
    return ""


def cpf_valido(cpf):
    """Dígitos verificadores do CPF (módulo 11) — a mesma conta de `gz_clinica_adesao`."""
    d = so_digitos(cpf)
    if len(d) != 11 or d == d[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(d[i]) * (tamanho + 1 - i) for i in range(tamanho))
        if (soma * 10) % 11 % 10 != int(d[tamanho]):
            return False
    return True


def cpf_formatado(cpf):
    """"000.000.000-00" (11 dígitos) ou ""."""
    d = so_digitos(cpf)
    return "%s.%s.%s-%s" % (d[:3], d[3:6], d[6:9], d[9:]) if len(d) == 11 else ""
