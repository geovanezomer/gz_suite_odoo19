# -*- coding: utf-8 -*-
"""19.0.2.16.0 — cláusula de aceite eletrônico nos termos de adesão e de inclusão (FM1, 2110a).

Os modelos de termo das Configurações (`gz_termos.adesao_modelo_id`, `gz_termos.inclusao_modelo_id`):
a versão em uso sem a cláusula ("... art. 10, §2º, da MP 2.200-2/2001") ganha uma versão nova,
publicada, com a cláusula antes do parágrafo do local e data (ou no fim) e os mesmos anexos; o
rascunho em aberto também a recebe. Os termos já emitidos continuam na versão deles (versão
publicada não muda). Idempotente: o texto que já tem "2.200-2" não muda. Texto PADRÃO, a validar
pelo jurídico (CHANGELOG). Instalação nova: a versão 1 dos dados já vem com a cláusula.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    novas = env["gz.contrato.modelo"]._gz_garantir_clausula_aceite()
    _logger.info("GZ Termos 19.0.2.16.0: %d versão(ões) nova(s) com a cláusula de aceite "
                 "eletrônico: %s", len(novas), ", ".join(novas.mapped("display_name")) or "nenhuma")
