{
    "name": "GZ Contratos",
    "summary": "Modelos de contrato versionados, partes, testemunhas e envio "
               "para assinatura eletrônica — com efeito ao concluir",
    "version": "19.0.1.13.1",
    "category": "Productivity",
    "author": "GZ Consultoria",
    "license": "LGPL-3",
    # Só o motor de assinatura: clínica e RH entram por pontes
    # (gz_contratos_clinica, ...), que acrescentam efeitos e campos.
    "depends": ["gz_sign", "mail", "base_setup", "base_vat"],
    "data": [
        "security/gz_contratos_groups.xml",
        "security/ir.model.access.csv",
        "security/gz_contratos_rules.xml",
        "report/contrato_report.xml",
        "views/tipo_views.xml",
        "views/modelo_views.xml",
        "views/contrato_views.xml",
        # 19/10/2026 — quem assina por cada empresa (antes das Configurações, que usam a ação)
        "views/empresa_views.xml",
        "views/config_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": True,
}
