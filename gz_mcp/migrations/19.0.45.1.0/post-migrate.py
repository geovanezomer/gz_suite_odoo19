# -*- coding: utf-8 -*-
"""Remove registros de ferramenta criados à mão, que duplicam o XML.

O QUE ACONTECEU (11/09/2026)
============================
As sete ferramentas do ciclo do lançamento apareciam na tela de Tools
e não chegavam ao assistente. A consulta ao banco mostrou CATORZE
linhas para sete nomes — cada uma duas vezes, uma `builtin` e outra
`decorator`.

A causa: o campo `implementation` tem default `'decorator'`, e o
operador criou as ferramentas pela interface enquanto elas não
apareciam (porque estavam fora do `<data>` no XML — outro defeito,
corrigido na 45.0.1). Essas cópias manuais ficaram.

Uma linha `decorator` sem `decorator_model` e `decorator_method` é
inútil: o gateway não tem como executá-la, porque não sabe qual
método chamar. Mas ela ocupa o nome, e o nome é como a ferramenta é
resolvida.

O QUE ESTA MIGRAÇÃO APAGA
=========================
Apenas linhas com `implementation = 'decorator'` SEM modelo e método
de origem. Essas só podem ter vindo de criação manual — o
`sync_tools` sempre preenche os dois.

O que vem do XML (`builtin`) e o que vem de decorador de verdade
ficam intactos.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        SELECT id, name FROM ai_tool
         WHERE implementation = 'decorator'
           AND (decorator_model IS NULL OR decorator_model = ''
                OR decorator_method IS NULL OR decorator_method = '')
    """)
    orfaos = cr.fetchall()
    if not orfaos:
        _logger.info("GZ MCP: nenhuma ferramenta órfã criada à mão.")
        return

    ids = tuple(r[0] for r in orfaos)
    nomes = sorted({r[1] for r in orfaos})
    cr.execute("DELETE FROM ir_model_data WHERE model = 'ai.tool' "
               "AND res_id IN %s", (ids,))
    cr.execute("DELETE FROM ai_tool WHERE id IN %s", (ids,))
    _logger.info(
        "GZ MCP: %s ferramenta(s) criada(s) à mão removida(s) — sem "
        "modelo e método de origem, o gateway não tinha como "
        "executá-las, e o nome duplicado impedia a resolução. "
        "Nomes: %s", len(ids), ", ".join(nomes[:15]))
