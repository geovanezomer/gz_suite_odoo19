# -*- coding: utf-8 -*-
"""Dias úteis no calendário brasileiro — agora só a porta de entrada do ``gz_base``.

Até 11/11/2026 o cálculo morava aqui, com a biblioteca ``workalendar`` (opcional: sem ela, só fim
de semana — e no ambiente de teste ela não está). Q9/ENG-05 (decisão do dono 11/11 13:02): uma
função só, com os feriados nacionais, num lugar de que todos dependem — ``gz_base.dias_uteis``,
cálculo próprio, sem dependência Python.

Este arquivo continua porque ``gz_mcp`` (``gz_anomalia``) e ``gz_automation`` (``gz_alerta``) o
importam. O que muda para quem chama: nada na assinatura; o padrão daqui continua o calendário
**bancário** (``bancario=True``: Carnaval, Cinzas, Corpus Christi e 31/12 não são úteis), que é o
de vencimento e liquidação. O padrão do ``gz_base`` é o civil (feriados nacionais), o do
expediente da clínica.
"""
from odoo.addons.gz_base import dias_uteis as _base

#: o cálculo não depende mais de biblioteca: sempre disponível
DISPONIVEL = True


def dia_util(data, bancario=True):
    """A data é dia útil? (padrão: calendário bancário)"""
    return _base.dia_util(data, bancario=bancario)


def motivo_nao_util(data, bancario=True):
    """Por que a data não é útil, em português; "" quando é útil."""
    return _base.motivo_nao_util(data, bancario=bancario)


def proximo_dia_util(data, bancario=True):
    """Primeiro dia útil a partir da data, inclusive."""
    return _base.proximo_dia_util(data, bancario=bancario)


def dias_uteis_entre(inicio, fim, bancario=True):
    """Quantidade de dias úteis no intervalo, incluindo as pontas."""
    return _base.dias_uteis_entre(inicio, fim, bancario=bancario)
