# -*- coding: utf-8 -*-
"""Semeia o `wl.send.log` com o que já saiu na última hora.

O teto por hora passou a ser contado por `wl.send.log`. Sem esta
semeadura, no instante do upgrade a contagem começa do zero e a primeira
hora fica sem proteção: as campanhas enviadas nos 60 minutos anteriores
deixariam de ser vistas, e um disparo grande poderia sair por cima delas
— exatamente o cenário que derruba o número.

Semear a partir de `wl.campaign.recipient` cobre o lado das campanhas.
Os envios de módulos-cliente (lembretes clínicos, cobrança, alertas)
estavam em memória de processo e se perdem no restart — não há de onde
recuperá-los. Fica uma folga residual de até uma hora, e só uma vez.
"""
import logging
from datetime import timedelta

from odoo import SUPERUSER_ID, api, fields

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    uma_hora_atras = fields.Datetime.now() - timedelta(hours=1)

    enviados = env["wl.campaign.recipient"].sudo().search_count([
        ("sent_date", ">=", uma_hora_atras),
        ("state", "in", ("sent", "delivered", "read")),
    ])
    if not enviados:
        _logger.info(
            "Whats MKT 7.0: nenhuma campanha na última hora, "
            "wl.send.log começa vazio.")
        return

    env["wl.send.log"].sudo().create({
        "sent_at": fields.Datetime.now(),
        "count": enviados,
        "source": "migracao:campanhas",
    })
    _logger.info(
        "Whats MKT 7.0: %s envio(s) de campanha da última hora semeados em "
        "wl.send.log, para o teto não recomeçar do zero no upgrade.",
        enviados)
