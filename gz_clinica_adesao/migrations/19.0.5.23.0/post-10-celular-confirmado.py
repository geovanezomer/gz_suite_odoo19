# -*- coding: utf-8 -*-
"""19.0.5.23.0 — FW2 (22/10/2026): o código pelos dois canais e o "celular não confirmado".

Antes desta versão o código saía SÓ pelo WhatsApp: todo pedido que passou da identificação (ou que
autenticou o navegador com o código) teve o celular confirmado pelo WhatsApp. Marca
`celular_confirmado_wa` neles — senão um código novo que chegasse só por e-mail (WhatsApp fora do
ar) poria o selo "Celular não confirmado" num celular que já foi provado. Fora: o pedido preenchido
pela recepção (Gestão de Contratos) que nunca confirmou código — o celular dele foi digitado pela
recepcionista e só é provado no aparelho da pessoa.

Idempotente (só liga o que está desligado); não mexe em `celular_nao_confirmado` (nasce falso).
"""
import logging

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE gz_clinica_adesao
           SET celular_confirmado_wa = TRUE
         WHERE COALESCE(celular_confirmado_wa, FALSE) = FALSE
           AND celular IS NOT NULL AND celular <> ''
           AND estado <> 'identificando'
           AND (COALESCE(pagina, '') <> 'Gestão de Contratos (recepção)'
                OR autenticado_em IS NOT NULL)""")
    _logger.info("FW2: %s pedido(s) com o celular confirmado pelo WhatsApp (antes da FW2).",
                 cr.rowcount)
