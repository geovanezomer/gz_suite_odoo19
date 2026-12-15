# -*- coding: utf-8 -*-
"""
Valor por extenso, em português do Brasil.

Um recibo sem o valor por extenso não cumpre a função que se espera dele.
A frase "recebi a importância de R$ 1.500,00 (mil e quinhentos reais)"
existe porque algarismo se adultera com uma canetada e o extenso não —
acrescentar um zero em "1.500" é trivial, reescrever "mil e quinhentos"
sem que apareça, não. É a mesma razão pela qual cheque traz os dois.

Função pura, sem ORM: é chamada dentro do QWeb, onde levantar exceção
estraga o documento inteiro. Qualquer entrada esquisita devolve string
vazia em vez de quebrar a renderização.

Não usamos ``num2words``: é dependência externa que o contêiner pode não
ter, e o custo de descobrir isso é o recibo falhando no balcão, com o
cliente na frente. O domínio aqui é pequeno e fechado — valores em reais
até a casa dos bilhões — e cabe em cem linhas.
"""

UNIDADES = (
    "zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete",
    "oito", "nove", "dez", "onze", "doze", "treze", "catorze", "quinze",
    "dezesseis", "dezessete", "dezoito", "dezenove",
)

DEZENAS = (
    "", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta",
    "setenta", "oitenta", "noventa",
)

CENTENAS = (
    "", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos",
    "seiscentos", "setecentos", "oitocentos", "novecentos",
)

# (singular, plural) por grupo de três casas, do menos para o mais
# significativo. O primeiro grupo não tem nome próprio.
ESCALAS = (
    ("", ""),
    ("mil", "mil"),
    ("milhão", "milhões"),
    ("bilhão", "bilhões"),
    ("trilhão", "trilhões"),
)


def _grupo_por_extenso(n):
    """Escreve um número de 1 a 999."""
    if n == 100:
        # "cem" só quando é exatamente cem; 101 é "cento e um".
        return "cem"

    partes = []
    centena, resto = divmod(n, 100)
    if centena:
        partes.append(CENTENAS[centena])

    if resto:
        if resto < 20:
            partes.append(UNIDADES[resto])
        else:
            dezena, unidade = divmod(resto, 10)
            if unidade:
                partes.append("%s e %s" % (DEZENAS[dezena], UNIDADES[unidade]))
            else:
                partes.append(DEZENAS[dezena])

    return " e ".join(partes)


def _inteiro_por_extenso(n):
    """Escreve um inteiro não negativo."""
    if n == 0:
        return "zero"

    # Quebra em grupos de três casas, do menos significativo para o mais.
    grupos = []
    while n > 0:
        n, grupo = divmod(n, 1000)
        grupos.append(grupo)

    if len(grupos) > len(ESCALAS):
        return ""  # fora do domínio; o chamador omite o extenso

    trechos = []
    for indice in range(len(grupos) - 1, -1, -1):
        grupo = grupos[indice]
        if not grupo:
            continue

        # "mil" e não "um mil"; já "um milhão" leva o "um".
        if indice == 1 and grupo == 1:
            texto = "mil"
        else:
            singular, plural = ESCALAS[indice]
            texto = _grupo_por_extenso(grupo)
            if singular:
                texto = "%s %s" % (texto, plural if grupo > 1 else singular)
        trechos.append(texto)

    if len(trechos) == 1:
        return trechos[0]

    # A conjunção antes do último grupo: "e" quando ele é menor que cem
    # ou centena redonda ("mil e quinhentos"), vírgula caso contrário
    # ("mil, duzentos e trinta").
    ultimo_valor = next(g for g in grupos if g)
    ligacao = " e " if (ultimo_valor < 100 or ultimo_valor % 100 == 0) else ", "
    return ligacao.join([", ".join(trechos[:-1]), trechos[-1]])


def valor_por_extenso(valor, moeda="real", moedas="reais",
                      centavo="centavo", centavos="centavos"):
    """Escreve um valor monetário por extenso.

    >>> valor_por_extenso(1)
    'um real'
    >>> valor_por_extenso(1234.56)
    'mil, duzentos e trinta e quatro reais e cinquenta e seis centavos'
    >>> valor_por_extenso(0.5)
    'cinquenta centavos'
    >>> valor_por_extenso(None)
    ''

    Devolve string vazia se o valor não for utilizável — no QWeb isso
    apenas omite o trecho, em vez de derrubar o documento.
    """
    # Ausência e zero são coisas DIFERENTES, e a distinção importa no
    # papel. `float(valor or 0)` apagava essa diferença: None virava
    # zero, e zero saía como "zero reais" — um recibo que diz "recebi a
    # importância de R$ 0,00 (zero reais)" parece quitação de nada, e é
    # pior que um recibo sem extenso nenhum.
    #
    # A regra: só valor POSITIVO tem extenso. Qualquer outra coisa
    # devolve vazio, e o QWeb simplesmente omite o trecho.
    if valor is None or valor == "":
        return ""
    try:
        valor = float(valor)
    except (TypeError, ValueError):
        return ""
    if valor <= 0:
        return ""

    # round antes de dividir: 0.1 + 0.2 em float chega a 0.30000000000000004,
    # e o truncamento direto escreveria "vinte e nove centavos".
    total_centavos = int(round(valor * 100))
    inteiro, cents = divmod(total_centavos, 100)

    partes = []
    if inteiro:
        texto = _inteiro_por_extenso(inteiro)
        if not texto:
            return ""
        # "um milhão DE reais", mas "um milhão e quinhentos mil reais".
        # A preposição entra só quando a última escala pronunciada é
        # milhão ou maior e não sobra nada abaixo dela.
        if inteiro >= 1000000 and inteiro % 1000000 == 0:
            partes.append("%s de %s" % (texto, moedas))
        else:
            partes.append("%s %s" % (texto, moeda if inteiro == 1 else moedas))
    if cents:
        texto = _inteiro_por_extenso(cents)
        partes.append("%s %s" % (texto, centavo if cents == 1 else centavos))

    # Sem partes só acontece se o arredondamento zerar um valor
    # positivo minúsculo — R$ 0,004, por exemplo. Vazio, pelo mesmo
    # motivo de cima.
    if not partes:
        return ""
    return " e ".join(partes)


def numero_br(valor):
    """1500.5 → "1.500,50". UIX-07 (avaliação de 11/11/2026): a tela pedia vírgula (A3) e mostrava
    ponto ("R$ 1500.00"). Função pura, como o extenso: é chamada no QWeb das páginas públicas, sem
    usuário logado nem idioma de sessão para o `format_amount` do Odoo."""
    try:
        texto = "{:,.2f}".format(float(valor or 0.0))
    except (TypeError, ValueError):
        return ""
    return texto.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def reais(valor):
    """1500.5 → "R$ 1.500,50"."""
    return "R$ " + numero_br(valor)
