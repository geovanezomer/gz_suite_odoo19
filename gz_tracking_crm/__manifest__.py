# -*- coding: utf-8 -*-
{
    "name": "GZ Rastreamento — CRM",
    "version": "19.0.2.0.0",
    "category": "Website",
    "summary": "Lead dos formulários do site, a origem de cada lead e as "
               "conversões do funil de volta ao Meta (Conversion Leads): cada "
               "estágio escolhido avisa o Meta, que otimiza para quem avança.",
    "author": "GZ Consultoria",
    "license": "LGPL-3",
    "depends": ["gz_tracking", "website_crm"],
    "data": [
        "security/ir.model.access.csv",
        "views/crm_lead_views.xml",
        "views/crm_regra_views.xml",
        "data/regras.xml",
    ],
    "auto_install": True,
    "installable": True,
}
