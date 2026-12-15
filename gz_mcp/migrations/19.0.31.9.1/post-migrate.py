# -*- coding: utf-8 -*-
"""Corrige as notas presas em 'lançada' sem fatura.

**O defeito.** `estado_lancamento` era campo armazenado, escrito no
momento do lançamento e nunca revisto. Quando alguém voltava a fatura a
provisório e a EXCLUÍA, o `ondelete='set null'` limpava o `move_id` —
mas o estado continuava 'lancada'.

A nota ficava num limbo: sem fatura, marcada como lançada, e a trava do
`action_lancar` impedia refazer. O operador via "Lançada" numa nota que
não existia em lugar nenhum da contabilidade.

Agora o campo é computado a partir do `move_id`. Esta migração conserta
o que já está gravado — sem ela, as notas afetadas continuariam presas
até alguém tocá-las.

DUAS COISAS a fazer, nesta ordem:

1. preservar quem foi marcada como IGNORADA. O estado deixou de ser a
   fonte dessa informação (agora é `gz_ignorada`), e sem a cópia a
   decisão humana se perderia no primeiro recompute;

2. limpar vínculo órfão — `move_id` apontando para fatura que não
   existe mais. O `ondelete` cobre a exclusão pelo ORM, não a que veio
   por SQL direto ou restauração parcial.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    # 1. Preserva as ignoradas ANTES de o compute rodar.
    # Lê da TABELA DE PASSAGEM, não da coluna.
    #
    # A coluna já pode ter sido reescrita: `estado_lancamento` virou
    # compute armazenado nesta versão, e qualquer recompute a deriva do
    # `move_id` — apagando a marca de IGNORADA, que é decisão humana e
    # não se recupera de lugar nenhum.
    #
    # O `pre-migrate` copiou os valores antes de o registry carregar a
    # definição nova. Ler dali é o que torna esta migração determinística
    # em vez de dependente da ordem em que as coisas acontecem.
    cr.execute("""
        SELECT 1 FROM information_schema.tables
         WHERE table_name = 'gz_nfe_estado_legado'
    """)
    tem_legado = bool(cr.fetchone())

    if tem_legado:
        cr.execute("""
            UPDATE gz_nfe_recebida r
               SET gz_ignorada = TRUE
              FROM gz_nfe_estado_legado l
             WHERE l.id = r.id
               AND l.estado_lancamento = 'ignorada'
        """)
    else:
        # Base em que o pre-migrate não rodou (instalação nova, ou
        # atualização parcial): cai no comportamento antigo, que ainda
        # funciona quando nada recomputou antes.
        _logger.warning(
            "GZ NF-e recebida: tabela de passagem ausente — lendo da "
            "coluna, que pode já ter sido recomputada.")
        cr.execute("""
            UPDATE gz_nfe_recebida
               SET gz_ignorada = TRUE
             WHERE estado_lancamento = 'ignorada'
        """)
    ignoradas = cr.rowcount

    # 2. Vínculo órfão: move_id apontando para fatura inexistente.
    cr.execute("""
        UPDATE gz_nfe_recebida r
           SET move_id = NULL
         WHERE r.move_id IS NOT NULL
           AND NOT EXISTS (
               SELECT 1 FROM account_move m WHERE m.id = r.move_id)
    """)
    orfaos = cr.rowcount

    # 3. O estado passa a refletir a realidade. O compute faria isso
    #    sozinho ao tocar cada registro, mas SQL resolve as 892 de uma
    #    vez — e sem depender de alguém abrir cada nota.
    cr.execute("""
        UPDATE gz_nfe_recebida
           SET estado_lancamento = CASE
                   WHEN gz_ignorada THEN 'ignorada'
                   WHEN move_id IS NOT NULL THEN 'lancada'
                   ELSE 'pendente'
               END
    """)

    cr.execute("""
        SELECT estado_lancamento, count(*)
          FROM gz_nfe_recebida GROUP BY estado_lancamento
    """)
    resumo = ", ".join("%s: %s" % (e or "?", n) for e, n in cr.fetchall())
    # A tabela de passagem cumpriu o papel. Deixá-la seria lixo que o
    # próximo leitor do banco não saberia explicar.
    cr.execute("DROP TABLE IF EXISTS gz_nfe_estado_legado")

    _logger.info(
        "GZ NF-e recebida: %s ignorada(s) preservada(s), %s vínculo(s) "
        "órfão(s) limpo(s). Estado após a correção — %s",
        ignoradas, orfaos, resumo)
