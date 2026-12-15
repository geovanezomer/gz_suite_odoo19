# -*- coding: utf-8 -*-
"""19.0.5.10.0 — onda c1 (A5, auditoria funcional de 17/10/2026): quem recomeçou e já enviou.

Antes desta versão, quem fechava a aba e refazia o pedido em outro aparelho deixava o primeiro em
"Preenchendo" (identificada) — e, depois de enviar o segundo, recebia "falta pouco para concluir"
e, tocando no link, mandava um segundo pedido do mesmo CPF. Agora o envio encerra os "Preenchendo"
que sobram do mesmo CPF (`_gz_incluir` → `_gz_encerrar_preenchendo`). Aqui, o mesmo para os que
já estão na base: todo pedido "Preenchendo" cujo CPF tem OUTRO pedido enviado e ainda aberto
(aguardando assinatura ou na conferência) é encerrado, com a nota "Encerrado sozinho: o mesmo CPF
seguiu no pedido X" — o lead sai do quadro e o "parou no meio" ainda na fila deixa de valer (a
mensagem só vale para "Preenchendo"). Nada mais muda: pedidos enviados, termos, vínculos e
contatos ficam como estão.

Idempotente: depois da primeira vez, não sobra "Preenchendo" com outro pedido aberto do CPF.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")

ABERTOS = ("aguardando_assinatura", "pendente")


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Adesao = env["gz.clinica.adesao"]
    abertos = Adesao.search([("estado", "in", ABERTOS), ("cpf", "!=", False)], order="id desc")
    valido = {}
    for pedido in abertos:
        valido.setdefault(pedido.cpf, pedido)          # o mais novo aberto de cada CPF
    sobras = Adesao.search([("estado", "=", "identificada"), ("cpf", "in", list(valido))],
                           order="id")
    for pedido in sobras:
        pedido._gz_encerrar_preenchendo(pedido, valido[pedido.cpf])
    _logger.info(
        "GZ Autoatendimento 19.0.5.10.0 (onda c1, A5): %s pedido(s) \"Preenchendo\" encerrado(s) "
        "porque o mesmo CPF já tinha outro pedido enviado e aberto (%s CPF(s) com pedido aberto).",
        len(sobras), len(valido))
