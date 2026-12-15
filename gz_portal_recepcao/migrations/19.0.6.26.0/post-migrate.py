# -*- coding: utf-8 -*-
"""19.0.6.26.0 — PRD-6 (decisão do dono Q12, 11/11/2026): a sessão da Gestão de Contratos fecha com
120 minutos sem uso por padrão (era 30).

O parâmetro `gz_portal_recepcao.inatividade_minutos` é gravado `noupdate` (`data/parametros.xml`):
um -u não muda o valor gravado. Aqui: se está no 30 de fábrica, vira 120; qualquer outro valor (o
que alguém escolheu em Definições) fica.
"""
import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.gz_portal_recepcao.models.ir_http import trocar_padrao_antigo

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    trocou = trocar_padrao_antigo(env)
    _logger.info("gz_portal_recepcao 19.0.6.26.0 (PRD-6): sessão de 120 min — %s",
                 "o 30 de fábrica virou 120" if trocou else "valor escolhido mantido")
