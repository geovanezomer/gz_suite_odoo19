# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Termos: ferramentas MCP",
    "version": "19.0.1.0.0",
    "category": "Healthcare",
    "summary": "Ler, versionar e publicar os termos do convênio por conversa "
               "(MCP).",
    "description": """
GZ Clínica — Termos no MCP (ponte)
==================================
As três ferramentas de termos (ler, nova versão, publicar) saem do
``gz_mcp_clinica``, que deixa de depender do ``gz_contratos_clinica``
(decisão D17). Os identificadores são TRANSFERIDOS para cá, e não apagados
e recriados: o consentimento configurado nelas é preservado.

Instala sozinho quando os dois lados estão instalados.
""",
    "author": "GZ Consultoria de Negócios & Investimentos",
    "website": "https://gzx.com.br",
    "license": "LGPL-3",
    "depends": ["gz_mcp_clinica", "gz_contratos_clinica"],
    "data": [
        "data/termos_tools.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": True,
}
