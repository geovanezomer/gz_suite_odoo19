# -*- coding: utf-8 -*-
{
    "name": "GZ MCP — Clínica",
    "version": "19.0.4.1.0",
    "category": "Productivity",
    "summary": "Libera os modelos de CONFIGURAÇÃO da clínica ao MCP",
    "author": "GZ Consultoria",
    "license": "LGPL-3",
    # Ponte: depende dos DOIS lados, e nenhum deles depende do outro.
    #
    # Pôr este dado dentro do `gz_clinica` faria a clínica exigir o MCP
    # inteiro; pôr no `gz_mcp` faria o MCP financeiro exigir o módulo
    # clínico. O padrão é o mesmo de `gz_portal_whatsapp` e
    # `gz_clinica_comissao`.
    "data": [
        "data/gz_clinica_tools.xml",
    ],
    # Sem `gz_contratos_clinica` desde o upgrade clínico (A4, 12/10/2026,
    # decisão D17): só as 3 ferramentas de termos dependiam dele, e elas
    # foram para a ponte `gz_contratos_clinica_mcp` (auto_install). Com a
    # dependência, quem tinha clínica e MCP era obrigado a instalar o
    # módulo de termos para ter a agenda no assistente.
    "depends": ["gz_mcp", "gz_clinica"],
    # SEM `data`: os acessos são semeados pelo hook.
    #
    # AUDITORIA 08/09/2026: o `data/mcp_acesso_data.xml` continuava
    # NO DISCO, só fora do manifesto. Arquivo que não carrega e
    # ninguém apagou é armadilha: quem for auditar o módulo lê o
    # XML e conclui que os acessos vêm dele. Removido — a
    # explicação abaixo, que é o que importa, fica aqui.
    #
    # `ai.tool.access` tem `unique(model_id)`, e um `<record>` para
    # modelo já configurado pela interface aborta a instalação com
    # `UniqueViolation` — foi o que derrubou o deploy de 30/08/2026.
    "post_init_hook": "post_init_hook",
    # Instala sozinho quando os dois lados existem — quem tem clínica e
    # MCP quer a ponte, e exigir instalação manual só produziria a
    # pergunta "por que o MCP não vê os procedimentos?".
    "auto_install": True,
    "installable": True,
}
