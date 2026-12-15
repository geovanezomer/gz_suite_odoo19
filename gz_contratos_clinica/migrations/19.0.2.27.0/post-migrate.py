# -*- coding: utf-8 -*-
"""19/11/2026 (dono): "sai todo o histórico, DESDE O INÍCIO. NÃO SÓ OS QUE NÃO FORAM ENVIADOS.
Motivo: eu criei um e-mail novo e quero padronizar o backup todo lá … que valha para todas as
empresas."

Na atualização: o corte do arquivo volta a 2000 e TODOS os termos, de TODAS as unidades, voltam a
"não arquivado" (`gz_arquivo_email_em` vazio). A primeira rotina depois do -u (ou "Enviar agora os
pendentes") manda o backup inteiro para o e-mail de arquivo de hoje — os assinados aprovados e os
cancelados com PDF, dos tipos que arquivam. Depois, cada termo volta a ir uma vez só."""
import logging

_logger = logging.getLogger(__name__)

CORTE = "gz_termos.arquivo_email_corte"
DESDE = "2000-01-01 00:00:00"


def migrate(cr, version):
    cr.execute("UPDATE ir_config_parameter SET value = %s WHERE key = %s", (DESDE, CORTE))
    if not cr.rowcount:
        cr.execute("INSERT INTO ir_config_parameter (key, value) VALUES (%s, %s)", (CORTE, DESDE))
    cr.execute("UPDATE gz_contrato SET gz_arquivo_email_em = NULL "
               "WHERE gz_arquivo_email_em IS NOT NULL")
    _logger.info("GZ Termos: backup por e-mail reaberto desde %s; %s termo(s) voltam a pendentes "
                 "(todas as unidades)", DESDE, cr.rowcount)
