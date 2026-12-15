# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Repasse no RH",
    "version": "19.0.1.2.0",
    "category": "Healthcare",
    "summary": "Leva a produção da clínica para o repasse do RH, como "
               "acréscimo \"Produção da clínica\" na competência.",
    "description": """
GZ Clínica — Repasse no RH (ponte)
==================================
Liga o repasse da clínica (``gz_clinica_repasse``) ao repasse mensal do RH
(``gz_rh_clts_pjs``). As regras da clínica mandam no VARIÁVEL; o RH segue
com o fixo e o fiscal (decisão D2).

Instala sozinho quando os dois lados estão instalados.
""",
    "author": "GZ Consultoria de Negócios & Investimentos",
    "website": "https://gzx.com.br",
    "license": "LGPL-3",
    "depends": ["gz_clinica_repasse", "gz_rh_clts_pjs"],
    "data": [
        "security/repasse_rh_security.xml",
        "security/ir.model.access.csv",
        "views/gz_repasse_views.xml",
        "views/hr_employee_views.xml",
        "views/gz_pj_valor_views.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": True,
}
