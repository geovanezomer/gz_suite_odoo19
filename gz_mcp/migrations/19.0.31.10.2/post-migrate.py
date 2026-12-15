# -*- coding: utf-8 -*-
"""Libera as notas presas em 'lançada' sem fatura.

**Por que uma segunda migração.** A primeira tornou o
`estado_lancamento` computado, e isso estava certo. Mas o compute nunca
era chamado quando a fatura era EXCLUÍDA: `ondelete='set null'` é
restrição do Postgres, que zera a coluna por SQL sem passar pelo ORM.

O `@api.depends('move_id')` não dispara com escrita direta no banco.
Resultado: notas continuaram entrando no limbo depois da correção — a
22892 é uma delas.

O gatilho agora existe (`unlink` em `account.move`). Esta migração
conserta o que ficou para trás.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    # Só o que está INCOERENTE: 'lancada' sem fatura. Não toca em quem
    # foi marcado como ignorado nem em quem tem fatura de verdade.
    cr.execute("""
        UPDATE gz_nfe_recebida
           SET estado_lancamento = 'pendente'
         WHERE move_id IS NULL
           AND estado_lancamento = 'lancada'
           AND (gz_ignorada IS NULL OR gz_ignorada = FALSE)
    """)
    liberadas = cr.rowcount

    # E o inverso: fatura existindo e estado não acompanhando. Menos
    # provável, mas a mesma classe de defeito.
    cr.execute("""
        UPDATE gz_nfe_recebida
           SET estado_lancamento = 'lancada'
         WHERE move_id IS NOT NULL
           AND estado_lancamento = 'pendente'
           AND (gz_ignorada IS NULL OR gz_ignorada = FALSE)
    """)
    corrigidas = cr.rowcount

    _logger.info(
        "GZ NF-e recebida: %s nota(s) liberada(s) do limbo "
        "('lançada' sem fatura) e %s corrigida(s) no sentido inverso.",
        liberadas, corrigidas)
