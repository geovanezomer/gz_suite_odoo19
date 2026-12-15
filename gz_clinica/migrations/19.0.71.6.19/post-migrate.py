# -*- coding: utf-8 -*-
"""Consolida as cidades duplicadas e remove a categoria.

**Pasta 19.0.71.6.19** — casa com a versão do manifesto.

Ela foi renomeada dezenove vezes ao longo da sessão, uma a cada
correção. Em 31/08/2026 o deploy no VPS mostrou o custo disso: cada
`tar -xzf` deixava a pasta anterior no disco, e o Odoo rodava TODAS as
migrações entre a versão instalada e a nova — inclusive as que já
tinham falhado. O Odoo só roda
a migração cuja pasta bate; escrevê-la em 70.3.0 e subir para 71 a
faria ser ignorada em silêncio, e a constraint nova falharia.

**As duplicatas vistas em 30/08/2026** — "ICARA" e "Icara", "MORRO DA
FUMACA" e "MORRO DA FUMAÇA" — vieram de duas causas somadas:

1. o `gz_localizar` filtrava por `state_id`, então contato com estado
   preenchido gerava registro separado do contato sem estado;
2. a constraint era `unique(name, state_id)`, que permitia isso.

Ambas corrigidas no código. Esta migração acerta o que já entrou: sem
ela, a constraint nova `unique(name)` **falharia na criação** por já
haver duplicata na tabela.
"""
import logging
import re
import unicodedata

_logger = logging.getLogger(__name__)


def _chave(nome):
    texto = unicodedata.normalize("NFKD", (nome or "").upper())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(t for t in re.split(r"[^A-Z]+", texto) if t)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables
             WHERE table_name = 'gz_clinica_cidade')
    """)
    if not cr.fetchone()[0]:
        return

    cr.execute("SELECT id, name, state_id FROM gz_clinica_cidade "
               "ORDER BY state_id NULLS LAST, id")
    grupos = {}
    for cid, nome, estado in cr.fetchall():
        grupos.setdefault(_chave(nome), []).append((cid, nome, estado))

    fundidas = 0
    for chave, registros in grupos.items():
        if len(registros) < 2:
            continue
        # O primeiro da ordem fica: `state_id NULLS LAST` faz o que TEM
        # estado vir primeiro, e ele é o mais completo.
        principal = registros[0][0]
        outros = [r[0] for r in registros[1:]]
        cr.execute("""
            UPDATE res_partner SET gz_cidade_id = %s
             WHERE gz_cidade_id IN %s
        """, (principal, tuple(outros)))
        cr.execute("DELETE FROM gz_clinica_cidade WHERE id IN %s",
                   (tuple(outros),))
        # Grafia consistente: Title Case, como o código passa a gravar.
        cr.execute("UPDATE gz_clinica_cidade SET name = INITCAP(name) "
                   "WHERE id = %s", (principal,))
        fundidas += len(outros)

    if fundidas:
        _logger.info(
            "GZ migração: %s cidade(s) duplicada(s) fundida(s). A "
            "unicidade passou a ser pelo nome, sem o estado.", fundidas)

    # `gz_categoria` deixou de existir: virou `gz_papel_ids`
    # (Many2many). A cascata do Selection classificava o funcionário
    # que também é paciente só como funcionário, e ele sumia do filtro
    # "Pacientes".
    #
    # A coluna some. Deixá-la faria o Odoo tentar ler um campo que não
    # está mais no modelo — e o `gz_papel_ids` é recomputado na
    # atualização, então nada se perde.
    cr.execute("""
        ALTER TABLE res_partner DROP COLUMN IF EXISTS gz_categoria
    """)
    _logger.info(
        "GZ migração: `gz_categoria` removida — os papéis passaram a "
        "ser Many2many, e um contato pode ter mais de um.")

    # "Representante" virou "Comissionado" — decidido em 30/08/2026.
    #
    # O registro já pode ter entrado com o código antigo. Renomear em
    # vez de recriar preserva os vínculos Many2many que já existirem.
    # **`name` é `translate=True`**, e no Postgres isso significa
    # coluna `jsonb` — não texto.
    #
    # O SQL anterior passava `'Comissionados'` puro e o banco recusava
    # com "invalid input syntax for type json". Erro que só aparece na
    # execução: nenhum verificador estático lê o tipo da coluna.
    #
    # `jsonb_build_object` monta `{"en_US": "Comissionados"}`, que é o
    # formato que o Odoo grava.
    cr.execute("""
        UPDATE gz_clinica_papel
           SET codigo = 'comissionado',
               name = jsonb_build_object('en_US', 'Comissionados')
         WHERE codigo = 'representante'
    """)
    if cr.rowcount:
        _logger.info(
            "GZ migração: papel 'representante' renomeado para "
            "'comissionado'.")

    # A chave normalizada da cidade nasceu na auditoria de 30/08/2026,
    # depois que o `gz_localizar` mostrou-se quadrático: fazia
    # `search([])` e normalizava cada nome, por contato.
    #
    # O compute a preenche na atualização, mas só para quem for
    # recomputado. Preencher aqui garante que a busca por igualdade
    # funcione desde o primeiro acesso.
    cr.execute("""
        UPDATE gz_clinica_cidade
           SET chave = UPPER(TRANSLATE(name,
                   'áàâãäéèêëíìîïóòôõöúùûüçÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ',
                   'aaaaaeeeeiiiiooooouuuucAAAAAEEEEIIIIOOOOOUUUUC'))
         WHERE chave IS NULL OR chave = ''
    """)
    if cr.rowcount:
        _logger.info(
            "GZ migração: chave preenchida em %s cidade(s).",
            cr.rowcount)

    # Por último: depende dos papéis já estarem renomeados.
    _recomputar_papeis(cr)


def _recomputar_papeis(cr):
    """Preenche `gz_papel_ids` nos contatos que já existem.

    **`Many2many` computado com `store=True` NÃO é recomputado no
    upgrade.** O Odoo refaz colunas de campos armazenados, e M2M é
    tabela de relação — fica vazia até alguém gravar o contato.

    O sintoma: o painel mostra os três papéis, porque os registros de
    `gz.clinica.papel` existem, e todo filtro volta vazio. Foi o que
    aconteceu em 30/08/2026, e a causa não é óbvia — o campo parece
    certo em toda inspeção estática.

    SQL direto e não ORM: o `_compute` do modelo depende do registry
    carregado, e o post-migrate roda antes disso estar garantido.
    """
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    if "gz.clinica.papel" not in env:
        return
    Partner = env["res.partner"].with_context(active_test=False)
    contatos = Partner.search([])
    if not contatos:
        return
    contatos._compute_gz_papeis()
    _logger.info(
        "GZ migração: papéis recomputados em %s contato(s). "
        "Many2many armazenado não é refeito pelo upgrade.",
        len(contatos))
