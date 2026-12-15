# -*- coding: utf-8 -*-
"""Capture the answer shapes of the OLD MCP reconciliation tools (fixtures of T16).

Run in ``odoo shell`` on a database WITHOUT ``gz_conciliacao_mcp`` installed
(old ``gz_mcp`` methods answer); everything is rolled back at the end::

    GZCM_SAIDA=/path/to/gz_conciliacao_mcp/tests/fixtures \\
    odoo-bin shell -c odoo.conf -d <db_without_bridge> --no-http < capturar_fixtures.py

Writes ``<tool>.json`` = ``{cenario: {chaves, aninhadas}}`` (successful scenarios)
plus ``_erros_antigo.json`` with the scenarios the old tool refused.
"""
import importlib.util
import json
import os

from odoo.tools import config

# ai.tool.execute writes its log in a separate cursor unless test mode: that cursor
# cannot see the (uncommitted, rolled back) MCP user created here.
config['test_enable'] = True

caminho = os.path.join(os.path.dirname(os.path.abspath(os.environ['GZCM_SAIDA'])), 'cenarios.py')
spec = importlib.util.spec_from_file_location('gzcm_cenarios', caminho)
cenarios = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cenarios)

assert not env['ir.module.module'].search(  # noqa: F821 — odoo shell globals
    [('name', '=', 'gz_conciliacao_mcp'), ('state', '=', 'installed')]), \
    'run on a database without the bridge'
ctx = cenarios.preparar(env)  # noqa: F821
resultados = cenarios.rodar(ctx, 'antigo', cenarios.chamador(ctx))
erros = {}
saida = os.environ['GZCM_SAIDA']
os.makedirs(saida, exist_ok=True)
for ferramenta, por_cenario in sorted(resultados.items()):
    formas = {}
    for cenario, resposta in por_cenario.items():
        if isinstance(resposta, dict) and '__erro__' in resposta:
            erros.setdefault(ferramenta, {})[cenario] = resposta['__erro__'][:500]
        else:
            formas[cenario] = cenarios.forma(resposta)
    with open(os.path.join(saida, '%s.json' % ferramenta), 'w') as arquivo:
        json.dump(formas, arquivo, indent=1, sort_keys=True, ensure_ascii=False)
with open(os.path.join(saida, '_erros_antigo.json'), 'w') as arquivo:
    json.dump(erros, arquivo, indent=1, sort_keys=True, ensure_ascii=False)
print('GZCM capturadas:', {k: sorted(v) for k, v in resultados.items()})
print('GZCM erros:', json.dumps(erros, indent=1, ensure_ascii=False))
env.cr.rollback()  # noqa: F821
