# -*- coding: utf-8 -*-
"""19.0.5.8.0 — termo recusado ou vencido não deixa mais o pedido parado (A4m). Dono: AD2E.

Até a 19.0.5.7.0 só "assinado" movia o pedido: com o termo recusado pelo titular, ou com o pedido
de assinatura vencido, o pedido ficava "aguardando assinatura" para sempre, sem ninguém saber
(caso real: AUT/2026/00023, ICA). Aqui, cada pedido em andamento cujo termo mais novo está
recusado ou vencido (`_gz_termo_com_problema`) volta para a conferência — `pendente` com o
alerta (`termo_alerta`), a linha em "O que conferir" e o prazo JÁ vencido, para a rotina de prazo
avisar os responsáveis depois do deploy. A equipe gera o termo novo pelo botão.

Sem mensagem a ninguém (§6.1): nem ao associado nem à equipe (contexto `gz_termo_sem_aviso`: só
estado, alerta e uma nota interna no histórico). Idempotente: pedido que já tem o alerta não é
tocado de novo.
"""
import logging

from odoo import SUPERUSER_ID, api
from odoo.addons.gz_clinica.models.gz_marcas import MARCA

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Adesao = env["gz.clinica.adesao"].sudo().with_context(gz_termo_sem_aviso=MARCA)
    pedidos = Adesao.search([("estado", "in", ("aguardando_assinatura", "pendente")),
                             ("termo_alerta", "=", False)], order="id")
    movidos = 0
    for pedido in pedidos:
        contrato, motivo = pedido._gz_termo_com_problema()
        if not motivo:
            continue
        with cr.savepoint():
            pedido._gz_termo_problema(contrato, motivo)
        movidos += 1
        _logger.info("Autoatendimento 19.0.5.8.0: %s com o termo %s %s → pendente, com o alerta "
                     "(sem mensagem).", pedido.name, contrato.name, motivo)
    _logger.info("Autoatendimento 19.0.5.8.0: %s pedido(s) com termo recusado/vencido voltaram "
                 "para a conferência.", movidos)
