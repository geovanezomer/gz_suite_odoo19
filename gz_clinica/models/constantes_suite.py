# -*- coding: utf-8 -*-
"""Obra 2811 (F4.2, ODO-5): "o dono decide" × "constante da suíte".

Constante da suíte é o valor que só muda com o advogado ou com o engenheiro, nunca por decisão do
dono numa tela de Definições. O valor passa a ser fixo no código; o parâmetro gravado FICA (nada se
apaga) e é ignorado — se alguém gravou um valor diferente, o log diz uma vez por processo que ele não
vale. Voltar a configurável é tirar a chave daqui e devolver o `get_param`.

Critério (brief da obra, 28/11): só vira constante o que NENHUMA das cinco unidades usa com valor
diferente do padrão (conferido na produção pelo MCP, só leitura, em 28/11/2026) e que nenhum teste da
suíte precisa variar. O que fica configurável e por quê está no relatório da frente D1.

Este arquivo não tem modelo (não entra no `models/__init__.py`); importe pelo caminho:
`from odoo.addons.gz_clinica.models.constantes_suite import constante`.
"""
import logging

_logger = logging.getLogger(__name__)

#: aviso mínimo de reajuste e de mudança relevante nos documentos públicos (dias). Prazo do
#: contrato (parecer jurídico): muda com o advogado, não com o dono. Produção: 30 (o padrão).
REAJUSTE_AVISO_DIAS = 30

#: chave do `ir.config_parameter` → o valor que vale
CONSTANTES = {
    "gz_clinica.reajuste_aviso_dias": REAJUSTE_AVISO_DIAS,
}

_avisados = set()


def constante(env, chave):
    """O valor fixo de `chave`; loga (uma vez por valor) se o parâmetro gravado é outro."""
    valor = CONSTANTES[chave]
    gravado = env["ir.config_parameter"].sudo().get_param(chave)
    if gravado not in (None, False, "") and str(gravado).strip() != str(valor):
        if (chave, gravado) not in _avisados:
            _avisados.add((chave, gravado))
            _logger.warning(
                "Constante da suíte: o parâmetro %s gravado (%s) é ignorado; vale %s "
                "(obra 2811, F4.2). O valor gravado continua no banco.", chave, gravado, valor)
    return valor
