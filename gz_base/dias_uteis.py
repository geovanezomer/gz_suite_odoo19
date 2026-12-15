# -*- coding: utf-8 -*-
"""Dias úteis no calendário brasileiro — a função única da suíte (Q9, ENG-05; 11/11/2026).

Por que aqui
------------
Havia quatro implementações: a do ``gz_addons`` (com feriados, mas só com a biblioteca
``workalendar`` instalada — sem ela, só fim de semana, e no ambiente de teste ela não está), duas
cópias da clínica "segunda a sexta" (``gz_clinica`` falecimento, ``gz_clinica_adesao`` registro para
o gestor) e fallbacks no ``gz_automation``/``gz_mcp``. O ``gz_base`` é de quem todos dependem e só
depende de ``base`` — por isso o cálculo é próprio, sem dependência Python.

Uso::

    from odoo.addons.gz_base.dias_uteis import dia_util, somar_dias_uteis

Os dois calendários
-------------------
* **civil** (``bancario=False``): os feriados nacionais de lei — 1º/1, Tiradentes (21/4), Dia do
  Trabalho (1º/5), Independência (7/9), Nossa Senhora Aparecida (12/10, Lei 6.802/1980), Finados
  (2/11), Proclamação da República (15/11), Consciência Negra (20/11, Lei 14.759/2023) e Natal —, mais
  a Sexta-feira Santa (feriado religioso que os municípios fixam: na prática, em todo o país). É o de
  expediente: "a resposta chega em N dias úteis".
* **bancário** (``bancario=True``): o civil mais Carnaval (segunda e terça), Quarta-feira de Cinzas,
  Corpus Christi e 31/12 (sem expediente bancário ao público). É o de vencimento e liquidação.

Carnaval e Corpus Christi são ponto facultativo — por isso ficam fora do civil. Feriado estadual e
municipal não entra (cada unidade teria o seu; ninguém pediu).
"""
from datetime import date, datetime, timedelta

#: nome em português de cada feriado (o mesmo texto da mensagem ao usuário)
_FIXOS_CIVIS = (
    ((1, 1), "Confraternização Universal"),
    ((4, 21), "Tiradentes"),
    ((5, 1), "Dia do Trabalho"),
    ((9, 7), "Independência"),
    ((10, 12), "Nossa Senhora Aparecida"),
    ((11, 2), "Finados"),
    ((11, 15), "Proclamação da República"),
    ((11, 20), "Consciência Negra"),
    ((12, 25), "Natal"),
)

_CACHE = {}


def pascoa(ano):
    """Domingo de Páscoa (calendário gregoriano; algoritmo de Meeus/Jones/Butcher)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741 — o nome do algoritmo
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = (h + l - 7 * m + 114) % 31 + 1
    return date(ano, mes, dia)


def feriados(ano, bancario=False):
    """{data: nome} dos feriados do ano no calendário pedido."""
    chave = (ano, bool(bancario))
    if chave not in _CACHE:
        domingo = pascoa(ano)
        dias = {date(ano, mes, dia): nome for (mes, dia), nome in _FIXOS_CIVIS}
        dias[domingo - timedelta(days=2)] = "Sexta-feira Santa"
        if bancario:
            dias[domingo - timedelta(days=48)] = "Carnaval"
            dias[domingo - timedelta(days=47)] = "Carnaval"
            dias[domingo - timedelta(days=46)] = "Quarta-feira de Cinzas"
            dias[domingo + timedelta(days=60)] = "Corpus Christi"
            dias[date(ano, 12, 31)] = "último dia útil bancário do ano"
        _CACHE[chave] = dias
    return _CACHE[chave]


def _data(valor):
    if isinstance(valor, str):
        return date.fromisoformat(valor[:10])
    if isinstance(valor, datetime):
        return valor.date()
    return valor


def dia_util(data, bancario=False):
    """A data é dia útil? (segunda a sexta e não feriado nacional do calendário pedido)"""
    if not data:
        return False
    data = _data(data)
    return data.weekday() < 5 and data not in feriados(data.year, bancario)


def motivo_nao_util(data, bancario=False):
    """Por que a data não é útil ("sábado", "domingo", o nome do feriado); "" quando é útil."""
    if not data:
        return ""
    data = _data(data)
    if data.weekday() == 5:
        return "sábado"
    if data.weekday() == 6:
        return "domingo"
    return feriados(data.year, bancario).get(data, "")


def proximo_dia_util(data, bancario=False):
    """O primeiro dia útil a partir da data, inclusive."""
    if not data:
        return data
    data = _data(data)
    while not dia_util(data, bancario):
        data += timedelta(days=1)
    return data


def somar_dias_uteis(inicio, quantos, bancario=False):
    """A data `quantos` dias úteis depois de `inicio` (o próprio `inicio` não conta)."""
    data = _data(inicio)
    while quantos > 0:
        data += timedelta(days=1)
        if dia_util(data, bancario):
            quantos -= 1
    return data


def dias_uteis_entre(inicio, fim, bancario=False):
    """Quantos dias úteis há no intervalo, contando as duas pontas."""
    if not (inicio and fim):
        return 0
    atual, fim = _data(inicio), _data(fim)
    total = 0
    while atual <= fim:
        total += dia_util(atual, bancario)
        atual += timedelta(days=1)
    return total
