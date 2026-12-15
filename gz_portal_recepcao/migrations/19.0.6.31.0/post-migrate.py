# -*- coding: utf-8 -*-
"""20/11/2026 (dono): a origem da recepção separada pelo jeito de assinar.

* "Recepção" (`utm_origem_recepcao`, noupdate) passa a "Recepção - Link Assinatura";
* os leads dessa origem cujo pedido nasceu em papel ou tem termo assinado à mão passam a "Recepção -
  Assinatura Presencial" (criada pelo `data/origem.xml`)."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    link = env.ref("gz_portal_recepcao.utm_origem_recepcao", raise_if_not_found=False)
    presencial = env.ref("gz_portal_recepcao.utm_origem_recepcao_presencial",
                         raise_if_not_found=False)
    if not (link and presencial):
        return
    link.write({"name": "Recepção - Link Assinatura"})
    pedidos = env["gz.clinica.adesao"].with_context(active_test=False).search(
        [("lead_id.source_id", "=", link.id)])
    papel = pedidos.filtered(lambda p: p.assinatura_papel or "papel" in (
        p.contrato_id | p.termo_ids).mapped("assinatura_meio"))
    leads = papel.lead_id.with_context(active_test=False).filtered(
        lambda lead: lead.source_id == link)
    leads.write({"source_id": presencial.id})
    _logger.info("Recepção: %s lead(s) passaram a 'Recepção - Assinatura Presencial'", len(leads))
