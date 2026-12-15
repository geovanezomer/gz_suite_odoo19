# -*- coding: utf-8 -*-
"""Selection values shared by the gzc.* models.

The technical keys mirror ``motor/tipos.py`` (FAIXAS, EXIBICOES, ACOES ...):
the engine writes them as-is, so the two lists must stay in sync. A test
(``test_modelos.TestSelecoes``) compares both sides.
"""

ACOES = [
    ('casar', 'Match'),
    ('lancar', 'Post'),
    ('transferir', 'Transfer'),
    ('intercompany', 'Intercompany'),
    ('nenhuma', 'None'),
]

FAIXAS = [
    ('verde', 'Green'),
    ('azul', 'Blue'),
    ('laranja', 'Orange'),
    ('nenhuma', 'None'),
]

EXIBICOES = [
    ('pronto', 'Ready'),
    ('confira', 'Check'),
    ('atencao', 'Attention'),
    ('sem', 'No suggestion'),
]

SENTIDOS = [
    ('entrada', 'Incoming'),
    ('saida', 'Outgoing'),
]

SENTIDOS_REGRA = SENTIDOS + [('ambos', 'Both')]
