# -*- coding: utf-8 -*-
"""20/11/2026 (dono): os fechamentos por origem, e nenhum lead sem origem.

* o lead do autoatendimento que está sem origem passa a "Comercial" (o que nasce daqui para frente
  já nasce assim, `crm_funil._gz_crm_aplicar`); a "Recepção" e a origem de anúncio ficam;
* o favorito "Fechamentos Comercial" de 03/11 (`filtro_crm_fechamentos_comercial`, noupdate) passa a
  "Fechamentos Geral", agrupado por unidade e origem. O novo "Fechamentos Comercial" (sem papel) é
  criado pelo `data/crm_site_filtros.xml`."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

CONTEXTO_GERAL = ('{"group_by": ["gz_unidade_id", "source_id"], "pivot_measures": ["__count", '
                  '"gz_dependentes_aprovados"], "pivot_row_groupby": ["gz_unidade_id", "source_id"]}')


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    comercial = env["crm.lead"]._gz_origem_comercial()
    env.flush_all()
    cr.execute("""UPDATE crm_lead SET source_id = %s
                   WHERE source_id IS NULL
                     AND id IN (SELECT lead_id FROM gz_clinica_adesao WHERE lead_id IS NOT NULL)""",
               (comercial.id,))
    marcados = cr.rowcount
    env.invalidate_all()
    filtro = env.ref("gz_clinica_adesao.filtro_crm_fechamentos_comercial", raise_if_not_found=False)
    if filtro:
        filtro.write({"name": "Fechamentos Geral", "context": CONTEXTO_GERAL})
    _logger.info("CRM: %s lead(s) do autoatendimento sem origem viraram \"Comercial\"; favorito "
                 "\"Fechamentos Comercial\" agora \"Fechamentos Geral\"", marcados)
