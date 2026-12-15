# -*- coding: utf-8 -*-
"""Preserva o `estado_lancamento` ANTES de ele virar campo computado.

**Por que esta metade precisa ser `pre-migrate`.** A versão 19.0.31.9.1
transforma `estado_lancamento` de campo armazenado em compute
armazenado. A partir do momento em que o Odoo carrega o registry com a
nova definição, **qualquer recompute reescreve a coluna** a partir do
`move_id` — e a informação de que uma nota foi marcada como IGNORADA,
que era uma decisão HUMANA, se perde.

A versão anterior deste script fazia tudo em `post-migrate`, lendo
`estado_lancamento = 'ignorada'` depois de o registry já estar
carregado. Funcionava — mas por sorte: bastava qualquer coisa disparar
um recompute antes (um `write` em `move_id` por outro script de
migração, um `_compute` em cascata) para a leitura vir vazia e a decisão
sumir sem que ninguém notasse.

Defeito silencioso clássico: o resultado é plausível — nenhuma nota
ignorada — e indistinguível de "não havia nenhuma".

**Por que uma tabela de passagem e não gravar direto em `gz_ignorada`.**
O campo `gz_ignorada` é NOVO nesta versão, e em `pre-migrate` a coluna
dele ainda não existe: o Odoo só cria colunas ao carregar o modelo, que
acontece depois. Guardar numa tabela própria é a única forma de a
informação atravessar as duas fases.

A tabela é apagada pelo `post-migrate` que a consome.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    # A coluna pode não existir em base muito antiga — nesse caso não há
    # o que preservar, e falhar aqui impediria a atualização inteira por
    # causa de uma cópia que seria vazia de todo jeito.
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'gz_nfe_recebida'
           AND column_name = 'estado_lancamento'
    """)
    if not cr.fetchone():
        _logger.info(
            "GZ NF-e recebida: coluna `estado_lancamento` ausente — nada "
            "a preservar.")
        return

    cr.execute("DROP TABLE IF EXISTS gz_nfe_estado_legado")
    cr.execute("""
        CREATE TABLE gz_nfe_estado_legado AS
        SELECT id, estado_lancamento
          FROM gz_nfe_recebida
         WHERE estado_lancamento IS NOT NULL
    """)
    cr.execute("SELECT COUNT(*) FROM gz_nfe_estado_legado")
    total = cr.fetchone()[0]

    cr.execute("""
        SELECT COUNT(*) FROM gz_nfe_estado_legado
         WHERE estado_lancamento = 'ignorada'
    """)
    ignoradas = cr.fetchone()[0]

    _logger.info(
        "GZ NF-e recebida: %s estado(s) copiado(s) para a tabela de "
        "passagem, dos quais %s IGNORADA(s) — a decisão humana que o "
        "recompute apagaria. O post-migrate consome e apaga a tabela.",
        total, ignoradas)
