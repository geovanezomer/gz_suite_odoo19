# -*- coding: utf-8 -*-
"""Reservation and disputes between lines (decision §3.5).

PURO: nada de Odoo.  Determinístico (ordena tudo por chaves totais).

Cada proposta principal de uma linha consome **recursos**:

* ``("aml", aml_id)`` — um item em aberto, com capacidade ``|residual|``;
* ``("linha", linha_id)`` — a outra ponta de uma transferência (L1), com
  capacidade ``|valor|`` daquela linha.

Por recurso:

1. ``Σ consumo ≤ capacidade`` (parciais que cabem, N:1) → todas mantêm;
2. senão ordena pela chave ``k = (ordem_camada, −força, |Δdias|, data, linha_id)``;
   se a 1ª é **estritamente menor que a 2ª em (camada, força)**, ela reserva e
   as demais **perdem** (o chamador as reavalia uma vez sem o recurso);
3. empate em (camada, força) → **todas** ficam "disputadas" (laranja), nenhuma
   reserva.

``reservas`` externas (sugestões vigentes de linhas fora do lote, V10):
tuplas ``(aml_id, linha_id, chave_k)`` ou ``(aml_id, linha_id, chave_k, consumo)``.
Sem ``consumo`` a reserva externa ocupa o item inteiro (conservador).  Reservas
de linhas que estão no lote são ignoradas (o lote recalcula as suas).
``chave_k`` é a tupla de :func:`chave` (aceita lista, como vem de JSON;
``camada`` pode vir como código ``"L2_documento"`` ou como índice).

Quando uma linha do lote **vence** uma reserva externa, a outra linha precisa
ser recalculada: :attr:`ResultadoAlocacao.externas_vencidas` lista os
``linha_id`` externos para o serviço reprocessar.
"""
from collections import namedtuple

from . import tipos as t

Aresta = namedtuple("Aresta", "recurso linha_id consumo capacidade chave data valor")
Aresta.__doc__ = """One resource consumed by a line's main proposal.

``recurso``: ``("aml", id)`` or ``("linha", id)``; ``consumo``/``capacidade``
in cents (magnitudes); ``chave``: :func:`chave`; ``data``/``valor``: date and
amount of the line (for the "disputed with dd/mm (R$ x)" chip)."""

Estado = namedtuple("Estado", "tipo recurso rival_linha_id rival_data rival_valor")
Estado.__doc__ = """Outcome for one line: ``tipo`` in {"mantem", "perde", "disputa"}."""

MANTEM = "mantem"
PERDE = "perde"
DISPUTA = "disputa"

ResultadoAlocacao = namedtuple("ResultadoAlocacao", "estados externas_vencidas")


def chave(camada, forca, dias, data, linha_id):
    """Strength key ``k`` of a proposal (smaller = stronger)."""
    ordem = camada if isinstance(camada, int) else t.ordem_camada(camada)
    return (ordem, -int(forca), int(dias), data.isoformat() if hasattr(data, "isoformat") else str(data),
            int(linha_id))


def _chave_externa(k):
    k = list(k)
    if k and isinstance(k[0], str):
        k[0] = t.ordem_camada(k[0])
    while len(k) < 5:
        k.append(0)
    return (int(k[0]), int(k[1]), int(k[2]), str(k[3]), int(k[4]))


def _forca(k):
    return k[:2]


def alocar(arestas, reservas=(), capacidades=None):
    """Allocate resources; returns :class:`ResultadoAlocacao`.

    :param arestas: iterable of :class:`Aresta` for the lines of the batch.
    :param reservas: external reservations (see module docstring).
    :param capacidades: ``{recurso: capacidade}`` for resources only known
        from external reservations (defaults to the batch edge capacity).
    """
    capacidades = dict(capacidades or {})
    por_recurso = {}
    linhas_lote = set()
    for a in arestas:
        por_recurso.setdefault(a.recurso, []).append(a)
        linhas_lote.add(a.linha_id)
        capacidades.setdefault(a.recurso, a.capacidade)
    externas = {}
    for reserva in reservas:
        aml_id, linha_id, k = reserva[0], reserva[1], reserva[2]
        if linha_id in linhas_lote:
            continue
        recurso = ("aml", int(aml_id))
        if recurso not in por_recurso:
            continue  # nobody in the batch wants it: nothing to decide
        consumo = reserva[3] if len(reserva) > 3 else capacidades.get(recurso, 0)
        externas.setdefault(recurso, []).append(Aresta(
            recurso, int(linha_id), abs(int(consumo)), capacidades.get(recurso, 0),
            _chave_externa(k), None, 0))

    estados = {}
    vencidas = set()

    def marcar(linha_id, estado):
        anterior = estados.get(linha_id)
        # disputa > perde > mantem (the most conservative outcome wins)
        ordem = {MANTEM: 0, PERDE: 1, DISPUTA: 2}
        if anterior is None or ordem[estado.tipo] > ordem[anterior.tipo]:
            estados[linha_id] = estado

    for recurso in sorted(por_recurso):
        internas = por_recurso[recurso]
        todas = sorted(internas + externas.get(recurso, []), key=lambda a: (a.chave, a.linha_id))
        capacidade = capacidades.get(recurso, 0)
        if sum(a.consumo for a in todas) <= capacidade:
            for a in internas:
                marcar(a.linha_id, Estado(MANTEM, recurso, None, None, None))
            continue
        primeira = todas[0]
        segunda = todas[1] if len(todas) > 1 else None
        if segunda is None or _forca(primeira.chave) < _forca(segunda.chave):
            for a in todas:
                interna = a in internas
                if a is primeira:
                    if interna:
                        marcar(a.linha_id, Estado(MANTEM, recurso, None, None, None))
                    continue
                if interna:
                    marcar(a.linha_id, Estado(PERDE, recurso, primeira.linha_id,
                                              primeira.data, primeira.valor))
                elif primeira in internas:
                    vencidas.add(a.linha_id)
            continue
        for a in internas:
            rival = next(b for b in todas if b is not a)
            marcar(a.linha_id, Estado(DISPUTA, recurso, rival.linha_id, rival.data, rival.valor))
    return ResultadoAlocacao(estados, tuple(sorted(vencidas)))
