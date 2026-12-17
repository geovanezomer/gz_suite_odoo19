# -*- coding: utf-8 -*-
"""Reforma Tributária 2027: a aritmética da CBS/IBS, em função PURA (RT27 E1, 17/12/2026).

Sem ORM e sem alíquota fixada: quem chama busca as alíquotas (``gz.classificacao.tributaria
.gz_aliquotas`` e o ISS da linha) e passa aqui, em FRAÇÃO (3% = ``0.03``). Tudo em ``Decimal``,
com arredondamento meio para cima (o da nota técnica aprovada pela contabilidade, GPR 17/12/2026).

Donos (PLANO RT27 §3)
---------------------
* :func:`arredondar` — o ÚNICO arredondamento de valor fiscal a 2 casas da suíte. O ``round()``
  de float arredonda 4,005 para 4,00 (o float guarda 4,00499…): 20.025,00 × 0,02% saía 4,00, e a
  Sefin cobra 4,01. ``gz_calcular`` chama este.
* :func:`calcular_embutido` — o ``vServ`` a partir do total contratado e a conferência das linhas.

O problema do embutido
----------------------
A cooperativa paga um TOTAL fechado. Com CBS/IBS "por fora" do serviço e o total igual, o valor do
serviço (``vServ``) é o que, somado à CBS e ao IBS, dá o total. A base da CBS/IBS é o serviço menos
o ISS (2027 a 2032)::

    vServ = total / (1 + (a_cbs + a_uf + a_mun) × (1 − aliq_iss))
    iss   = r(vServ × aliq_iss);  base = vServ − iss;  cada tributo = r(base × a)

Quando a soma NÃO pode bater
----------------------------
A soma ``vServ + CBS + IBS`` cresce ESTRITAMENTE com o ``vServ`` (o ISS sobe no máximo 0,01 por
centavo de serviço, então a base nunca desce), mas aos saltos: somar 0,01 ao serviço às vezes faz
a soma andar 0,02 ou 0,03 (tributos cruzando a meia-casa no mesmo passo). Para ~3,9% dos totais
não existe ``vServ`` exato (sobra 0,01) e, para ~0,02%, a sobra mínima é 0,02 (medido em 1,4 milhão
de totais entre 100 e 100.000 com as alíquotas da GPR e da ICA). Nesses casos nenhum tributo é
forçado — cada um continua ``r(base × a)``, que é o que o Ambiente Nacional recalcula — e
escolhe-se o MAIOR ``vServ`` cuja soma fica abaixo do total: a nota nunca cobra mais que o
contratado (decisão Q3 do dono) e ``residuo`` (``total − soma``) volta para quem chama avisar.
"""
from decimal import ROUND_HALF_UP, Decimal

CENTAVO = Decimal("0.01")
ZERO = Decimal("0.00")
#: Quantos centavos a busca anda a partir da estimativa. A estimativa erra uns poucos centavos
#: (o arredondamento de 4 parcelas); 50 é folga larga e garante que o laço termina.
_JANELA = 50


def dec(valor):
    """``Decimal`` a partir de float/str/int sem herdar o erro binário do float (4.16 → 4.16)."""
    if isinstance(valor, Decimal):
        return valor
    return Decimal(str(valor if valor is not None else 0))


def arredondar(valor):
    """Duas casas, meio para cima (0,005 → 0,01). Devolve ``Decimal``."""
    return dec(valor).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def decompor(vserv, aliq_iss, a_cbs, a_uf, a_mun):
    """Os tributos de um ``vServ`` dado: ISS, base, CBS, IBS UF e IBS Mun (todos ``Decimal``)."""
    vserv = arredondar(vserv)
    iss = arredondar(vserv * dec(aliq_iss))
    base = vserv - iss
    return {
        "vserv": vserv,
        "iss": iss,
        "base": base,
        "cbs": arredondar(base * dec(a_cbs)),
        "ibs_uf": arredondar(base * dec(a_uf)),
        "ibs_mun": arredondar(base * dec(a_mun)),
    }


def soma_nota(partes):
    """``vServ + CBS + IBS UF + IBS Mun`` — o que o tomador paga antes das retenções."""
    return partes["vserv"] + partes["cbs"] + partes["ibs_uf"] + partes["ibs_mun"]


def calcular_embutido(total, aliq_iss, a_cbs, a_uf, a_mun):
    """Decompõe o total contratado em serviço + CBS + IBS UF + IBS Mun.

    Alíquotas em FRAÇÃO (ISS 3% = ``0.03``; CBS 4,16% = ``0.0416``). Devolve ``dict`` de
    ``Decimal``: ``vserv, iss, base, cbs, ibs_uf, ibs_mun`` e ``residuo`` (``total − soma``: zero
    quando a decomposição é exata; a menor sobra possível, sempre ≥ 0, quando não é).

    ``ValueError`` para total ≤ 0 ou alíquota negativa — e nunca laço sem fim (janela fixa).
    """
    total = arredondar(total)
    if total <= 0:
        raise ValueError("O total contratado precisa ser positivo (recebido: %s)." % total)
    aliq_iss, a_cbs, a_uf, a_mun = (dec(a) for a in (aliq_iss, a_cbs, a_uf, a_mun))
    if min(aliq_iss, a_cbs, a_uf, a_mun) < 0 or aliq_iss >= 1:
        raise ValueError("Alíquota fora do intervalo: ISS %s, CBS/IBS %s/%s/%s."
                         % (aliq_iss, a_cbs, a_uf, a_mun))
    estimado = arredondar(total / (1 + (a_cbs + a_uf + a_mun) * (1 - aliq_iss)))
    estimado = max(min(estimado, total), CENTAVO)

    partes = decompor(estimado, aliq_iss, a_cbs, a_uf, a_mun)
    # A soma cresce com o vServ: anda para baixo enquanto passar do total e, depois, para cima
    # enquanto o centavo seguinte ainda couber. O resultado é o maior vServ com soma ≤ total.
    for _i in range(_JANELA):
        if soma_nota(partes) <= total or partes["vserv"] <= CENTAVO:
            break
        partes = decompor(partes["vserv"] - CENTAVO, aliq_iss, a_cbs, a_uf, a_mun)
    else:
        raise ValueError("Não foi possível decompor o total %s (janela esgotada)." % total)
    for _i in range(_JANELA):
        seguinte = decompor(partes["vserv"] + CENTAVO, aliq_iss, a_cbs, a_uf, a_mun)
        if soma_nota(seguinte) > total:
            break
        partes = seguinte
    else:
        raise ValueError("Não foi possível decompor o total %s (janela esgotada)." % total)
    residuo = total - soma_nota(partes)
    if residuo < 0:      # só com total de 0,01 e tributo arredondado para cima: impossível hoje
        raise ValueError("O total %s não comporta os tributos." % total)
    return dict(partes, residuo=residuo)
