# -*- coding: utf-8 -*-
"""Limpeza do "efeito falhou" FALSO (auditoria de 28/09/2026).

Até a 19.0.1.5.0, a mensagem "Efeito executado" lia a seleção do campo
related `efeito` como lista — no Odoo 19 ela é uma função, e o TypeError
caía no tratamento de falha: o efeito tinha sido EXECUTADO, mas o contrato
ficava "falhou", com uma atividade "efeito pendente" falsa.

Corrige SÓ esses: assinado, "falhou" e a mensagem exatamente deste erro.
Falha verdadeira de efeito continua como está.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)
ASSINATURA_DO_ERRO = "'function' object is not iterable"


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Contrato = env["gz.contrato"].with_context(gz_contrato_interno=True)
    falsos = Contrato.search([("estado", "=", "assinado"), ("efeito_estado", "=", "falhou"),
                              ("efeito_mensagem", "ilike", ASSINATURA_DO_ERRO)])
    if not falsos:
        return
    falsos.write({"efeito_estado": "executado", "efeito_mensagem": False})
    atividades = env["mail.activity"].search([
        ("res_model", "=", "gz.contrato"), ("res_id", "in", falsos.ids),
        ("summary", "=", "Contrato assinado: efeito pendente")])
    atividades.unlink()
    for contrato in falsos:
        contrato.message_post(body="Correção automática: o efeito tinha sido executado; "
                                   "o aviso de falha era um defeito, já corrigido.")
    _logger.info("GZ Contratos: %s contrato(s) com 'efeito falhou' falso corrigidos; "
                 "%s atividade(s) falsa(s) removida(s).", len(falsos), len(atividades))
