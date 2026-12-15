# -*- coding: utf-8 -*-
"""Internal markers that a JSON-RPC caller cannot forge (audit findings B-4 and M-2; V24, V28).

A context key sent over JSON-RPC can only hold JSON values (strings, numbers, lists...). The
markers below are Python objects living in this process: a context carries one of them only
when trusted Python code of the suite put it there, never because a client sent it.

* :func:`contexto_mcp` — the MCP bridge (``gz_conciliacao_mcp``) wraps its ``gzc.api.aplicar``
  calls with it; only then the public API records the decision in channel ``mcp``.
* :func:`contexto_regras_internas` — the ready-made Brazilian rules created by
  ``services.regras.ativar_regras_br`` are exempt from the "generic rule" check of the model.

The API strips the MCP marker right after reading it, so it never travels further down.
"""

CHAVE_CANAL = 'gzc_canal_interno'
CHAVE_REGRAS = 'gzc_regras_internas'


class _Marcador:
    """A unique, non-serializable token (``repr`` only for debugging)."""
    __slots__ = ('nome',)

    def __init__(self, nome):
        self.nome = nome

    def __repr__(self):
        return '<gzc internal marker %s>' % self.nome


_PONTE_MCP = _Marcador('mcp')
_REGRAS_INTERNAS = _Marcador('regras')


def contexto_mcp():
    """Context of the MCP bridge calls to ``gzc.api.aplicar``."""
    return {CHAVE_CANAL: _PONTE_MCP}


def veio_da_ponte_mcp(env):
    return env.context.get(CHAVE_CANAL) is _PONTE_MCP


def contexto_regras_internas():
    """Context of the rules the module itself creates (ready-made Brazilian rules)."""
    return {CHAVE_REGRAS: _REGRAS_INTERNAS}


def regras_internas(env):
    return env.context.get(CHAVE_REGRAS) is _REGRAS_INTERNAS
