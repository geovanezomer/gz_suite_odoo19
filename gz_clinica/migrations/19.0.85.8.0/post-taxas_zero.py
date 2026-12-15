# -*- coding: utf-8 -*-
"""Obra 2811 — taxas zero (decisão do dono, 28/11/2026 01:39).

"Taxa de adesão e taxa de inclusão de dependente = 0 em todos os planos e unidades." Em 28/11 a
produção tinha: planos 1, 3, 4 e 5 com adesão 0 e inclusão R$ 36; o 6 com adesão 0 e inclusão R$ 20;
o 2 já zerado pelo MCP. Esta migração zera os dois campos em TODOS os planos (ativos e arquivados).

É SQL, como a `19.0.85.7.0/post-quarentena_zero.py`, porque o `write` do plano exige "Nova versão"
para mudar campo contratual (`CAMPOS_CONTRATUAIS`) de plano com associados — e aqui a mudança só
FAVORECE quem aderiu (ninguém passa a pagar mais). Idempotente; os valores de antes ficam no log, por
plano, para quem quiser voltar (os campos continuam configuráveis por plano, pela "Nova versão").
"""
import logging

_logger = logging.getLogger(__name__)

CONDICAO = "(COALESCE(taxa_adesao, 0) <> 0 OR COALESCE(taxa_inclusao_dependente, 0) <> 0)"


def migrate(cr, version):
    if not version:
        return
    cr.execute("SELECT id, name, active, taxa_adesao, taxa_inclusao_dependente "
               "FROM gz_clinica_plano_comercial WHERE %s ORDER BY id" % CONDICAO)
    antes = cr.fetchall()
    for pid, nome, ativo, adesao, inclusao in antes:
        _logger.info("gz_clinica (obra 2811, taxas zero): plano %s (%s%s) tinha taxa de adesão %s e "
                     "taxa de inclusão de dependente %s; as duas passam a 0.",
                     pid, nome, "" if ativo else ", arquivado", adesao or 0, inclusao or 0)
    cr.execute("UPDATE gz_clinica_plano_comercial SET taxa_adesao = 0, taxa_inclusao_dependente = 0 "
               "WHERE %s" % CONDICAO)
    _logger.info("gz_clinica (obra 2811, taxas zero): taxas zeradas em %s plano(s).", cr.rowcount)
