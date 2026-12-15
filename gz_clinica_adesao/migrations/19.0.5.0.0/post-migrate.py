# -*- coding: utf-8 -*-
"""Avisar por e-mail vira a central (03/10/2026).

A chave "Enviar o termo assinado por e-mail à unidade" (19.0.4.2.0) foi
absorvida pelo momento "termo assinado". Quem a tinha LIGADA continua
recebendo: o momento fica ligado, com o contato da empresa (o e-mail do
cadastro, para onde o envio ia) entre os destinatários."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""SELECT 1 FROM information_schema.columns
                   WHERE table_name = 'res_company' AND column_name = 'gz_adesao_email_termo'""")
    if not cr.fetchone():
        return
    cr.execute("SELECT id FROM res_company WHERE gz_adesao_email_termo")
    ids = [linha[0] for linha in cr.fetchall()]
    env = api.Environment(cr, SUPERUSER_ID, {})
    for empresa in env["res.company"].browse(ids):
        empresa.write({"gz_adesao_m_assinado": True,
                       "gz_adesao_m_assinado_ids": [(4, empresa.partner_id.id)]})
        _logger.info("Avisar por e-mail: %s — termo assinado ligado, para %s",
                     empresa.name, empresa.partner_id.email)
