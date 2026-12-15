# -*- coding: utf-8 -*-
"""19.0.5.26.0 — FR13 (24/10/2026): o prazo para conferir entre 1 e 720 horas.

Em produção as unidades chegaram a ter `gz_adesao_prazo_horas = 999999999`: a conta do prazo
estourava e o `prazo_em` dos pedidos ficava com o carimbo antigo — a área mostrava "prazo vencido"
em todos. O valor foi corrigido à mão (hoje 24 h), mas o prazo dos pedidos abertos continua o
antigo. Aqui: UMA recomputação do prazo dos pedidos ABERTOS na conferência de todas as unidades,
com o prazo ATUAL de cada uma (`_gz_adesao_recalcular_prazos`), sem aviso nem e-mail. Idempotente
(só grava o que muda)."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    empresas = env["res.company"].with_context(active_test=False).search([])
    mudou = empresas._gz_adesao_recalcular_prazos()
    _logger.info("FR13: prazo refeito em %s pedido(s) na conferência (prazo atual da unidade).",
                 mudou)
