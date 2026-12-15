# -*- coding: utf-8 -*-
"""Confere se a marca de IGNORADA sobreviveu à migração 19.0.31.9.1.

**Por que este script existe, e por que ele só CONFERE.**

A versão 19.0.31.9.1 transformou `estado_lancamento` em compute
armazenado. Junto com ela ia um `post-migrate` que preservava as notas
marcadas como IGNORADA — decisão humana que o compute não sabe derivar,
porque ela não está no `move_id`.

A auditoria de 29/08/2026 encontrou o defeito: aquele script lia
`estado_lancamento` DEPOIS de o registry já ter carregado a definição
nova. Funcionava enquanto nada tivesse recomputado antes — e bastava um
`write` em `move_id` por outro script, ou um compute em cascata, para a
leitura vir vazia e a decisão sumir. Silenciosamente: o resultado
"nenhuma nota ignorada" é indistinguível de "não havia nenhuma".

A correção (um `pre-migrate` que copia os valores antes) foi escrita e
está em `migrations/19.0.31.9.1/pre-migrate.py`. **Mas ela só ajuda base
que ainda não passou por aquela versão.** Numa base já atualizada — o
VPS está em 19.0.31.10.2 — o Odoo não reexecuta migração de versão
anterior, e o dado, se foi perdido, não volta: a informação não existe
em lugar nenhum de onde reconstituí-la.

Então aqui não há o que corrigir. O que há é o que se deve fazer quando
não se pode corrigir: **medir e avisar**, para que alguém decida com o
número na frente em vez de descobrir por acaso.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        SELECT 1 FROM information_schema.tables
         WHERE table_name = 'gz_nfe_recebida'
    """)
    if not cr.fetchone():
        return

    cr.execute("""
        SELECT
            COUNT(*) FILTER (WHERE gz_ignorada) AS ignoradas,
            COUNT(*) FILTER (
                WHERE NOT COALESCE(gz_ignorada, FALSE)
                  AND move_id IS NULL) AS pendentes_sem_fatura,
            COUNT(*) AS total
          FROM gz_nfe_recebida
    """)
    ignoradas, pendentes, total = cr.fetchone()

    if total and not ignoradas and pendentes:
        _logger.warning(
            "GZ NF-e recebida: NENHUMA nota marcada como ignorada, e %s "
            "sem fatura. Pode ser o estado real da base — ou as marcas "
            "de IGNORADA podem ter se perdido na migração 19.0.31.9.1, "
            "cujo script lia a coluna depois de ela virar compute (ver "
            "a auditoria de 29/08/2026).\n\n"
            "Não há como distinguir os dois casos a partir do banco: a "
            "decisão de ignorar uma nota não é derivável do move_id. Se "
            "alguém da operação lembrar de ter ignorado notas antes da "
            "atualização e elas estiverem aparecendo como pendentes, "
            "marque-as de novo — são %s candidatas.",
            pendentes, pendentes)
    else:
        _logger.info(
            "GZ NF-e recebida: %s nota(s) ignorada(s), %s pendente(s) sem "
            "fatura, %s no total. A marca de ignorada sobreviveu.",
            ignoradas, pendentes, total)
