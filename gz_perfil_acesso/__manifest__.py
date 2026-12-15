# -*- coding: utf-8 -*-
{
    "name": "GZ Perfis de Acesso",
    "version": "19.0.1.3.0",
    "category": "Tools",
    "summary": "Perfis acumuláveis de acesso por área — RH, Clínica, "
               "Comercial, Financeiro",
    "author": "Convsul",
    "license": "LGPL-3",
    # ------------------------------------------------------------------
    # Dependências
    #
    # A lista é longa de propósito. A alternativa seria usar
    # `env.ref(..., raise_if_not_found=False)` num post_init_hook e
    # silenciar o que faltasse — mas aí um módulo ausente vira perfil
    # incompleto sem ninguém perceber, e perfil incompleto é permissão
    # concedida por engano.
    #
    # Com `depends` declarado, o Odoo recusa a instalação e o erro
    # aparece no deploy, não na segunda-feira.
    # ------------------------------------------------------------------
    "depends": [
        "base",
        "account",
        "hr",
        "hr_expense",
        "sales_team",
        "sale",
        "crm",
        "contacts",
        "website",
        "event",
        "base_accounting_kit",
        "whatsapp_mkt",
        "gz_clinica",
        "gz_addons",
        "gz_automation",
        "gz_sign",
        "gz_mcp", "gz_contratos",
    ],
    "data": [
        "security/gz_grupos_visibilidade.xml",
        "security/gz_perfis.xml",
        "data/gz_menus_raiz.xml",
        "views/gz_perfil_views.xml",
        "views/gz_partner_extrato_fix.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
