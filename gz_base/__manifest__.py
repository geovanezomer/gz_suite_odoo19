# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "GZ | Base",
    "version": "19.0.2.8.0",
    "category": "Technical",
    "summary": "Infraestrutura compartilhada entre os módulos GZ",
    "description": """
GZ | Base
=========

Infraestrutura comum, sem domínio de negócio.

Por que existe um 13º módulo depois de consolidar 22 em 12
-----------------------------------------------------------
A consolidação removeu módulos que não tinham razão para existir
separados — pontes com auto_install, painéis que pertenciam ao
financeiro, ferramentas MCP espalhadas.

Este tem razão, e é a única possível: código compartilhado por módulos
que NÃO dependem uns dos outros. O mixin de extensão precisa estar
disponível para gz_mcp, gz_fechamento, gz_automation e gz_addons — e
nenhum deles depende dos outros. Colocá-lo no gz_addons obrigaria o
gz_mcp a carregar sale, website_sale, event_sale, hr e l10n_br para
usar quarenta linhas de tratamento de erro.

A regra que o mantém pequeno: **aqui só entra o que é usado por dois ou
mais módulos e não pertence a nenhum domínio.** Nada de regra de
negócio e nada de modelo de dados. A única tela é a lista de implantação
("O que falta configurar", B2 0811r): o ponto é daqui, as verificações
são de cada módulo dono. Se um dia este manifesto listar dependência
além de 'base', a regra foi quebrada.

O que oferece hoje
------------------
``gz.extensivel`` — mixin com ``_gz_contribuir``, que isola a
contribuição de cada módulo nos pontos de extensão. Um implementador
quebrado deixa de derrubar a cadeia inteira. ``@gz_despacho`` marca o
ponto em que o erro tem de subir (envio, assinatura, cobrança).

Utilitários puros, importados por quem precisa (pacote B3, 12/11/2026):

* ``hoje.py`` — o "hoje" e o fuso da UNIDADE (``hoje``, ``agora``,
  ``fuso``), nunca o UTC do servidor nem o fuso do usuário;
* ``dias_uteis.py`` — dias úteis com os feriados nacionais;
* ``bibliotecas.py`` — a lista única de bibliotecas Python da suíte; ao
  subir, um aviso no log para cada uma que falta a um módulo instalado;
* ``lint.py`` — verificadores estáticos (data UTC, ``except`` largo,
  acoplamento escondido, versão × CHANGELOG), com catracas que só descem.

E os tokens do visual teal (``static/src/css/tokens_convsul*.css``): a
fonte única das cores, que os módulos de tela referenciam. Arquivo de
estilo não é tela: continua sem view, sem menu e sem regra de negócio.


``res.company._gz_pendencias()`` — o que falta configurar em cada
unidade; cada módulo soma o seu pedaço. A tela "O que falta configurar"
(Configurações › Usuários e empresas) e a ferramenta MCP
``configuracao_pendente`` leem a mesma lista.
""",
    "author": "GZ Consultoria",
    "website": "https://gzx.com.br",
    "license": "AGPL-3",
    # Só 'base'. Ver a regra no texto acima.
    "depends": ["base"],
    "data": [
        "security/ir.model.access.csv",
        "views/layouts_email.xml",
        "views/gz_pendencias_views.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": True,
}
