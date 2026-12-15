# -*- coding: utf-8 -*-
"""19/11/2026 (dono): "que a primeira vez que rodasse pegasse todos os termos" — a data de corte do
arquivo por e-mail volta a 2000: a próxima execução da rotina manda o histórico inteiro (assinados
aprovados e cancelados com PDF) que ainda não foi. Cada termo continua indo uma vez só
(`gz_arquivo_email_em`)."""
import logging

_logger = logging.getLogger(__name__)

CORTE = "gz_termos.arquivo_email_corte"
DESDE = "2000-01-01 00:00:00"


def migrate(cr, version):
    cr.execute("UPDATE ir_config_parameter SET value = %s WHERE key = %s", (DESDE, CORTE))
    if not cr.rowcount:
        cr.execute("INSERT INTO ir_config_parameter (key, value) VALUES (%s, %s)", (CORTE, DESDE))
    _logger.info("GZ Termos: arquivo por e-mail reaberto desde %s (histórico vai na próxima rotina)",
                 DESDE)
