# -*- coding: utf-8 -*-
"""Semeia as réguas do espelho de ponto.

A fonte `rh.espelho_sem_assinatura` existia desde a versão anterior e
NÃO tinha régua pronta: quem quisesse cobrar assinatura teria de criar
do zero — e quem não descobrisse a tela ficaria sem. Nenhuma fonte
nasce sem régua (padrão da casa).

Idempotente: as réguas de cobrança de nota, já semeadas antes com o
texto que o operador possa ter ajustado, não são tocadas.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    from odoo.addons.gz_rh_clts_pjs.hooks import gz_semear_reguas_rh
    gz_semear_reguas_rh(env)
    _logger.info("gz_rh_clts_pjs: réguas do RH conferidas/semeadas.")
