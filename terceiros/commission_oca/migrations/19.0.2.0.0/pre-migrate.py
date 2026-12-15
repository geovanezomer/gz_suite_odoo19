# -*- coding: utf-8 -*-
"""Renomeia res.partner.agent_ids -> commission_agent_ids.

AUDITORIA DAS MIGRAÇÕES (07/09/2026) — este arquivo tinha DUAS
formas de abortar um upgrade, ambas confirmadas contra o fonte do
Odoo 19 (`odoo/modules/migration.py`):

1. **Assinatura recusada.** O original era `def migrate(env, version)`
   sob o decorador `@openupgrade.migrate()`. O `functools.wraps` do
   decorador preserva `__wrapped__`, e `inspect.signature()` o SEGUE
   por padrão — então o Odoo enxerga `(env, version)`, compara com
   `VALID_MIGRATE_PARAMS` (`cr|_cr`, `version|_version`) e levanta
   `TypeError`. Verificado empiricamente, não por leitura.

2. **Import indisponível.** `openupgradelib` não está declarado em
   `external_dependencies` nem instalado. O `exec_script` transforma
   o ImportError em erro de upgrade.

Como a migração só dispara para base vinda de versão anterior à
19.0.2.0.0, o defeito ficaria dormindo até o dia em que alguém
atualizasse uma instalação antiga — e aí o upgrade inteiro pararia,
por um módulo OCA que ninguém está olhando.

A renomeação continua valendo e está preservada: SQL direto, sem
dependência externa, idempotente (só age se a coluna velha existir e
a nova não).
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    # Idempotência por inspeção do schema: rodar de novo, ou rodar
    # numa base que já nasceu com o nome novo, não faz nada.
    cr.execute("""
        SELECT column_name
          FROM information_schema.columns
         WHERE table_name = 'res_partner'
           AND column_name IN ('agent_ids', 'commission_agent_ids')
    """)
    colunas = {linha[0] for linha in cr.fetchall()}
    if "agent_ids" not in colunas or "commission_agent_ids" in colunas:
        return

    cr.execute(
        "ALTER TABLE res_partner "
        "RENAME COLUMN agent_ids TO commission_agent_ids")
    # O registro do campo acompanha, senão o ORM recria a coluna velha
    # no primeiro carregamento e o dado renomeado fica órfão.
    cr.execute("""
        UPDATE ir_model_fields
           SET name = 'commission_agent_ids'
         WHERE name = 'agent_ids'
           AND model = 'res.partner'
    """)
    _logger.info(
        "commission_oca: res_partner.agent_ids renomeado para "
        "commission_agent_ids.")
