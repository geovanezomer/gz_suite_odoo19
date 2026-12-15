# -*- coding: utf-8 -*-
"""Subset-sum search with a hard budget (decision §3.3 L5, ENG §1.3).

PURO: nada de Odoo.  Determinístico: a mesma entrada (na mesma ordem)
produz o mesmo resultado; quem chama ordena os itens (vencimento, id).

* :func:`combinar` procura combinações de ``min_itens..max_itens`` itens cuja
  soma é ``alvo ± tol``.  Primeiro tenta o **atalho** "os k mais antigos fecham
  a soma" (prefixos da lista).  Depois faz uma busca em profundidade com poda
  e para quando acha **duas** combinações (o bastante para dizer "ambíguo")
  ou quando o **orçamento** de avaliações acaba.  Cada item tentado conta uma
  avaliação; há também um teto de tempo de segurança (só para entradas
  patológicas; com o orçamento padrão de 20.000 avaliações ele nunca é
  atingido e o resultado continua determinístico).
* Nunca trava: o pior caso é ``orcamento`` avaliações.

Itens são ``(chave, valor)`` com ``valor`` em centavos; o sinal é ignorado
(compara-se a magnitude), porque candidatos de uma linha têm todos o mesmo
sinal.
"""
import time
from collections import namedtuple

#: Safety net only (seconds).  The node budget is what normally stops.
LIMITE_TEMPO_PADRAO = 2.0

ResultadoCombinacao = namedtuple(
    "ResultadoCombinacao",
    "exatas atalho esgotou avaliacoes",
)
ResultadoCombinacao.__doc__ = """\
``exatas``: up to 2 combinations found (tuples of keys, in item order);
``atalho``: the prefix combination when "the k oldest close the amount", else None;
``esgotou``: True when the budget (or the safety time limit) ran out before
the search space was exhausted — uniqueness is then unknown;
``avaliacoes``: evaluations spent."""


def combinar(alvo, itens, max_itens=6, orcamento=20000, tol=0, min_itens=2,
             max_solucoes=2, limite_tempo=LIMITE_TEMPO_PADRAO):
    """Find combinations of ``itens`` summing to ``|alvo| ± tol``.

    :param itens: sequence of ``(chave, valor)`` in the caller's order.
    :returns: :class:`ResultadoCombinacao`.
    """
    alvo = abs(alvo)
    lista = [(k, abs(v)) for k, v in itens if v]
    n = len(lista)
    max_itens = max(0, min(max_itens, n))
    if n < min_itens or max_itens < min_itens or orcamento <= 0:
        return ResultadoCombinacao((), None, False, 0)

    # Shortcut: the k oldest (prefix) close the amount.
    atalho = None
    soma = 0
    for k in range(max_itens):
        soma += lista[k][1]
        if k + 1 >= min_itens and abs(soma - alvo) <= tol:
            atalho = tuple(chave for chave, _v in lista[:k + 1])
            break
        if soma > alvo + tol:
            break

    # suffix[i] = sum of values from i to the end (reachability pruning).
    sufixo = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        sufixo[i] = sufixo[i + 1] + lista[i][1]

    estado = {"avaliacoes": 0, "esgotou": False}
    exatas = []
    caminho = []
    prazo = time.monotonic() + limite_tempo if limite_tempo else None

    def busca(inicio, soma):
        for i in range(inicio, n):
            if len(exatas) >= max_solucoes or estado["esgotou"]:
                return
            if estado["avaliacoes"] >= orcamento or (
                    prazo is not None and estado["avaliacoes"] % 256 == 0 and time.monotonic() > prazo):
                estado["esgotou"] = True
                return
            estado["avaliacoes"] += 1
            if soma + sufixo[i] < alvo - tol:
                return  # even all the remaining items cannot reach the target
            valor = lista[i][1]
            nova = soma + valor
            if nova > alvo + tol:
                continue
            caminho.append(i)
            if len(caminho) >= min_itens and abs(nova - alvo) <= tol:
                exatas.append(tuple(lista[j][0] for j in caminho))
            elif len(caminho) < max_itens:
                busca(i + 1, nova)
            caminho.pop()

    busca(0, 0)
    return ResultadoCombinacao(tuple(exatas), atalho, estado["esgotou"], estado["avaliacoes"])
