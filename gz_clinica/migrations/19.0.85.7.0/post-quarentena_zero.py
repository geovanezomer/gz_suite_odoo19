# -*- coding: utf-8 -*-
"""19.0.85.7.0 — quarentena zero (decisão do dono, 24/11/2026 19:09).

"Temos que facilitar a vida da recepcionista e a inclusão de titulares e dependentes; não podemos colocar ninguém em
quarentena." Em 24/11 os 6 planos de produção estavam com 180 dias (o padrão antigo do campo, nunca escolhido). Esta
migração zera TODOS os planos (ativos e arquivados). É SQL porque o `write` do plano exige "Nova versão" para mudar regra
de plano com associados — e aqui a mudança só FAVORECE quem aderiu (ninguém perde direito). Idempotente; os valores de
antes ficam no log para quem quiser voltar (o campo continua configurável por plano).
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("SELECT id, name, quarentena_reinclusao_dias FROM gz_clinica_plano_comercial "
               "WHERE COALESCE(quarentena_reinclusao_dias, 0) <> 0 ORDER BY id")
    antes = cr.fetchall()
    for pid, nome, dias in antes:
        _logger.info("gz_clinica 19.0.85.7.0: plano %s (%s) tinha quarentena de %s dia(s); passa a 0.",
                     pid, nome, dias)
    cr.execute("UPDATE gz_clinica_plano_comercial SET quarentena_reinclusao_dias = 0 "
               "WHERE COALESCE(quarentena_reinclusao_dias, 0) <> 0")
    _logger.info("gz_clinica 19.0.85.7.0: quarentena zerada em %s plano(s).", cr.rowcount)
