# -*- coding: utf-8 -*-
"""19.0.85.7.0 — O2C (onda 2 do ciclo do contrato): o legado de "um titular só" (D10).

Marca (`gz_titular_unico_legado`) os vínculos ativos de dependente das pessoas que já eram
dependentes ativas de MAIS DE UM titular quando a regra entrou — sem escolher nenhuma família — e
abre uma atividade ao administrador por pessoa (a lista "Dependente de mais de um titular", em
Configurações › Convênios). Não apaga nem desliga nada; idempotente (marcar de novo é o mesmo, e a
atividade aberta não se duplica). A atualização não quebra: a regra Python não reconfere o que já
está gravado, e entre legados a regra não se barra.

`end-` (e não `post-`): roda depois de TODOS os módulos atualizados, com o ORM inteiro carregado,
e o nome da tarefa deixa os outros arquivos da pasta livres para as outras tarefas da onda 2."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Vinculo = env["gz.clinica.paciente.convenio"]
    marcados = Vinculo._gz_titular_unico_legado_marcar()
    feitas = Vinculo._gz_titular_unico_legado_avisar()
    _logger.info("gz_clinica 19.0.85.7.0 (O2C): %s vínculo(s) de %s pessoa(s) marcados como "
                 "\"dependente de mais de um titular\"; %s atividade(s) ao administrador.",
                 len(marcados), len(marcados.paciente_id), len(feitas))
