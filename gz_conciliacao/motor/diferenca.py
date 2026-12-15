# -*- coding: utf-8 -*-
"""Difference between a statement line and what it settles (decision §3.6).

PURO: nada de Odoo.  Tudo em centavos inteiros.

``s = sinal(valor)``, ``A = |valor|``, ``R = Σ|residual usado|``,
``Δ = A − R``:

* ``Δ = 0`` → fecha, sem :class:`~.tipos.Diferenca`;
* ``|Δ| ≤ tol_valor`` (com ``tol_valor > 0``) → conta como valor exato para a
  faixa (V7-a): a diferença vai para a conta de **arredondamento**; sem essa
  conta configurada a proposta fica com teto azul (``account_id=None``);
* imaterial (``|Δ| ≤ min(dif_abs, dif_pct · R)``) **e** conta da natureza
  configurada → ``modo='baixar'``;
* senão: ``A < R`` → ``modo='parcial'`` (o título fica com resíduo);
  ``A > R`` → ``modo='adiantamento'`` (o kernel lança o excedente como
  adiantamento ou deixa na transitória: decisão humana, nunca automática).

Natureza da baixa (§3.6): entrada ``Δ>0`` juros recebidos; entrada ``Δ<0``
desconto concedido; saída ``Δ<0`` desconto obtido; saída ``Δ>0`` juros pagos;
``|Δ| < 0,10`` → arredondamento, se a conta existir.  A tarifa (entrada
``Δ<0``) só entra por escolha do usuário (:func:`natureza_baixa` com
``preferir_tarifa=True``), nunca na sugestão automática.
"""
from . import tipos as t

#: |Δ| below this (cents) prefers the rounding account (§3.6: "< 0,10").
LIMITE_ARREDONDAMENTO = 10


def sinal(valor):
    return 1 if valor > 0 else -1


def imaterial(delta, base, config):
    """True if ``|delta| ≤ min(dif_abs, dif_pct · base)`` (integer arithmetic).

    ``dif_pct_bp`` is in basis points (0,5 % = 50), so the percentage test is
    ``|Δ| · 10000 ≤ dif_pct_bp · base`` — no float, no rounding surprise.
    """
    delta = abs(delta)
    return delta <= config.dif_abs and delta * 10000 <= config.dif_pct_bp * abs(base)


def natureza_baixa(valor_linha, delta, config, preferir_tarifa=False):
    """Difference account kind for a write-off of ``delta = |A| − R``."""
    if abs(delta) < LIMITE_ARREDONDAMENTO and config.conta_diferenca("arredondamento"):
        return "arredondamento"
    entrada = valor_linha > 0
    if entrada:
        if delta > 0:
            return "juros_recebidos"
        if preferir_tarifa and abs(delta) <= config.dif_abs and config.conta_diferenca("tarifa"):
            return "tarifa"
        return "desconto_concedido"
    return "juros_pagos" if delta > 0 else "desconto_obtido"


def calcular(valor_linha, residuais, config, preferir_tarifa=False):
    """:class:`~.tipos.Diferenca` for a line of ``valor_linha`` settling ``residuais``.

    ``residuais``: the residuals (any sign) of the items used.  Returns
    ``None`` when ``Δ = 0``.
    """
    a = abs(valor_linha)
    r = sum(abs(x) for x in residuais)
    delta = a - r
    if delta == 0:
        return None
    if config.tol_valor > 0 and abs(delta) <= config.tol_valor:
        conta = config.conta_diferenca("arredondamento")
        if conta:
            return t.Diferenca(valor=delta, modo="baixar", natureza="arredondamento",
                               account_id=conta, material=False)
        return t.Diferenca(valor=delta, modo="parcial" if delta < 0 else "adiantamento",
                           natureza="arredondamento", account_id=None, material=False)
    material = not imaterial(delta, r, config)
    if not material:
        natureza = natureza_baixa(valor_linha, delta, config, preferir_tarifa)
        conta = config.conta_diferenca(natureza)
        if conta:
            return t.Diferenca(valor=delta, modo="baixar", natureza=natureza,
                               account_id=conta, material=False)
    return t.Diferenca(valor=delta, modo="parcial" if delta < 0 else "adiantamento",
                       natureza=None, account_id=None, material=material)


def conta_como_exata(diferenca, config):
    """True when the difference does not prevent green (§3.4-2 with V7-a).

    No difference, or a difference inside ``tol_valor`` booked to the
    configured rounding account.  A small write-off outside the tolerance
    (L6, e.g. R$ 0,05 with ``tol_valor = 0``) is still a difference: blue.
    """
    if diferenca is None:
        return True
    return (config.tol_valor > 0 and abs(diferenca.valor) <= config.tol_valor
            and diferenca.natureza == "arredondamento" and diferenca.modo == "baixar"
            and diferenca.account_id is not None)


def alocar_parcial(valor, itens):
    """Split ``|valor|`` over ``itens`` by due date (§3.6, partial mode).

    ``itens``: ``[(aml_id, |residual|), ...]`` already in due-date order.
    Each item receives up to its residual in sequence; the last one used
    receives what is left.  Returns ``((aml_id, centavos), ...)`` (only items
    that receive something).
    """
    resto = abs(valor)
    saida = []
    for aml_id, residual in itens:
        if resto <= 0:
            break
        parte = min(abs(residual), resto)
        saida.append((aml_id, parte))
        resto -= parte
    if resto > 0 and saida:
        aml_id, parte = saida[-1]
        saida[-1] = (aml_id, parte + resto)
    return tuple(saida)
