# -*- coding: utf-8 -*-
from odoo import SUPERUSER_ID, api

EVENTOS = ("adesao", "inclusao", "exclusao", "cancelamento")


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    novos = [env.ref("gz_contratos_clinica.tipo_termo_%s" % e,
                     raise_if_not_found=False) for e in EVENTOS]
    contratos = env["gz.contrato"].search([
        ("tipo_id.efeito", "in", list(EVENTOS)),
        ("tipo_id", "not in", [t.id for t in novos if t]),
        ("estado", "not in", ("assinado", "cancelado", "recusado"))])
    for contrato in contratos:
        contrato.action_cancelar()
