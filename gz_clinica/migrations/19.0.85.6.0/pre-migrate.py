# -*- coding: utf-8 -*-
"""19.0.85.6.0 — P1 da onda 1 (C1/ENG-1/ODO-2/BUG-01): antes de o índice "um titular por UC" nascer.

O Odoo cria o índice único `gz_clinica_paciente_convenio_gz_um_titular_por_uc` no fim da carga
(`registry.finalize_constraints` → `post_constraint`); se a base já tiver uma UC com dois titulares
ativos no mesmo convênio, o PostgreSQL recusa e o Odoo só REGISTRA no log, deixando a regra sem a
garantia do banco. Por isso a ordem é esta, AQUI, na pré-migração:

1. as colunas `gz_uc_chave` e `gz_uc_legado` nascem antes do ORM (com a coluna já existente, o Odoo
   não recalcula o compute armazenado na carga — então ele tem de sair certo daqui);
2. a chave é preenchida pela MESMA regra do compute (`_compute_gz_uc_chave` / `uc.uc_chave`): os
   dígitos da UC importada (`numero_digitos`, senão `numero`) ou, sem ela, do número digitado, sem os
   zeros à esquerda — só nos convênios por UC (cooperativa); nos outros, vazia;
3. TODAS as linhas de titular ativo de cada (convênio, chave) com mais de um titular ficam marcadas
   `gz_uc_legado` — sem escolher ninguém. O índice as ignora; a lista "UC com mais de um titular"
   (Configurações › Convênios) é a lista de trabalho, e a atividade do administrador sai no
   `end-migrate.py` (com o ORM inteiro carregado).

Por que a pré e não só a pós-migração: a pós também rodaria antes do índice (que só nasce no fim
da carga), mas aí a chave sairia do compute do ORM na carga e a marca do legado viria depois — a
pré deixa as duas colunas prontas e conferíveis em SQL ANTES do ORM, o mesmo desenho do Odoo 20
(20.0.5.0.0), e a pasta deixa o `post-migrate.py` para as outras tarefas da onda 1. O teste
`test_o1a_uc_titular.TestO1aMigracao` confere que a chave do SQL é a do compute.
Produção (MCP, 20/11/2026): nenhuma UC duplicada; a pré-migração confere de novo no dia e loga.
Faça o backup antes do `-u` (procedimento de sempre).
"""
import logging

_logger = logging.getLogger(__name__)

#: a chave em SQL — a mesma conta de `uc.uc_chave` (só dígitos, sem zeros à esquerda; vazio = NULL)
SQL_CHAVE = r"""NULLIF(ltrim(regexp_replace(COALESCE(
        (SELECT NULLIF(u.numero_digitos, '') FROM gz_clinica_uc u WHERE u.id = v.uc_id),
        (SELECT NULLIF(u.numero, '') FROM gz_clinica_uc u WHERE u.id = v.uc_id),
        v.numero_identificacao, ''), '\D', '', 'g'), '0'), '')"""


def migrate(cr, version):
    if not version:
        return
    cr.execute("ALTER TABLE gz_clinica_paciente_convenio "
               "ADD COLUMN IF NOT EXISTS gz_uc_chave varchar, "
               "ADD COLUMN IF NOT EXISTS gz_uc_legado boolean")
    cr.execute("""
        UPDATE gz_clinica_paciente_convenio v
           SET gz_uc_chave = CASE WHEN c.is_cooperativa THEN %s END
          FROM res_partner c
         WHERE c.id = v.convenio_id
           AND gz_uc_chave IS DISTINCT FROM (CASE WHEN c.is_cooperativa THEN %s END)
    """ % (SQL_CHAVE, SQL_CHAVE))
    _logger.info("gz_clinica 19.0.85.6.0 (P1): chave da UC gravada em %s vínculo(s).", cr.rowcount)
    cr.execute("""
        WITH grupos AS (
            SELECT convenio_id, gz_uc_chave FROM gz_clinica_paciente_convenio
             WHERE ativo AND tipo_titularidade = 'titular' AND gz_uc_chave IS NOT NULL
             GROUP BY convenio_id, gz_uc_chave HAVING count(*) > 1)
        UPDATE gz_clinica_paciente_convenio v SET gz_uc_legado = TRUE
          FROM grupos g
         WHERE v.convenio_id = g.convenio_id AND v.gz_uc_chave = g.gz_uc_chave
           AND v.ativo AND v.tipo_titularidade = 'titular'
           AND v.gz_uc_legado IS NOT TRUE
    """)
    if cr.rowcount:
        _logger.warning("gz_clinica 19.0.85.6.0 (P1): %s titular(es) em UC com mais de um titular "
                        "ativo no mesmo convênio ficaram marcados como legado (lista \"UC com mais "
                        "de um titular\"; atividade ao administrador no fim da atualização).",
                        cr.rowcount)
    else:
        _logger.info("gz_clinica 19.0.85.6.0 (P1): nenhuma UC com mais de um titular ativo no "
                     "mesmo convênio.")
