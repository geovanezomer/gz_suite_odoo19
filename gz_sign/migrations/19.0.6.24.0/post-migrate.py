# -*- coding: utf-8 -*-
"""Carimbo do tempo com o FreeTSA como primeira opção (20/11/2026).

A coluna `gz_tsa_servico` nasce com o padrão "freetsa" em todas as empresas (inclusive as
arquivadas). Quem já tinha um endereço próprio em `gz_tsa_url` continua com ele: passa a
"Outro servidor". Em produção, em 20/11/2026, as cinco empresas estavam com o endereço vazio.
Loga, por empresa, o que ficou.
"""
import logging

_logger = logging.getLogger(__name__)
PREFIXO = "GZ Sign 19.0.6.24.0"


def migrate(cr, version):
    cr.execute("""
        UPDATE res_company
           SET gz_tsa_servico = CASE WHEN coalesce(trim(gz_tsa_url), '') <> '' THEN 'outro'
                                     ELSE 'freetsa' END
         WHERE gz_tsa_servico IS NULL
            OR (gz_tsa_servico = 'freetsa' AND coalesce(trim(gz_tsa_url), '') <> '')
    """)
    cr.execute("SELECT id, name, gz_tsa_servico, gz_tsa_url FROM res_company ORDER BY id")
    for empresa_id, nome, servico, endereco in cr.fetchall():
        _logger.info("%s: empresa %s (%s) — carimbo do tempo: %s%s", PREFIXO, empresa_id, nome,
                     servico, (" (%s)" % endereco) if servico == "outro" else "")
