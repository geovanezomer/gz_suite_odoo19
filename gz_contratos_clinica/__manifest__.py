{
    "name": "GZ Contratos — Clínica",
    "summary": "Termos automáticos da clínica: adesão, inclusão, exclusão e "
               "cancelamento enviados ao titular para assinar",
    "version": "19.0.2.37.0",
    "category": "Productivity",
    "author": "GZ Consultoria",
    "license": "LGPL-3",
    # PONTE (princípio da suíte): o gz_clinica não depende de contratos nem
    # de assinatura. Com os dois instalados, esta ponte entra sozinha.
    "depends": ["gz_contratos", "gz_clinica"],
    "auto_install": True,
    "data": [
        "security/ir.model.access.csv",
        # Página dos termos assinados por token (fundação a0, 15/10/2026 — AD1P).
        "security/regras_termo_link.xml",
        "data/termos_data.xml",
        # FR3 (22/10/2026, D-R4): o termo aditivo de dados (tipo, modelo e versão).
        "data/termo_aditivo_data.xml",
        # Correção 1 da obra 0512 (Q54): o texto da saída a pedido do próprio dependente.
        "data/termo_exclusao_proprio_data.xml",
        "views/contrato_views.xml",
        "views/vinculo_views.xml",
        "views/config_views.xml",
        "data/termo_link_dados.xml",
        "views/termo_link_views.xml",
        # S9 (obra ARQ F3): a cláusula da multa própria do dependente na versão do termo.
        "views/multa_dependente_views.xml",
        "views/termos_publico_templates.xml",
        # FR7 (24/10/2026): o arquivo diário dos termos assinados por e-mail (corte e rotina).
        "data/arquivo_email_dados.xml",
    ],
    "installable": True,
}
