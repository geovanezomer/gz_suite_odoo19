# gz_contratos_clinica_mcp — Termos do convênio no MCP (ponte)

Versão 19.0.1.0.0 (upgrade clínico, 10/2026; tarefa A4, decisão D17).

Dá ao assistente (MCP) as três ferramentas dos **termos do convênio**:
adesão, inclusão, exclusão e cancelamento.

## Por que existe

As ferramentas viviam no `gz_mcp_clinica`, que por causa delas dependia do
`gz_contratos_clinica`. Quem tinha clínica e MCP era obrigado a instalar o
módulo de termos só para ter a agenda no assistente. Agora o
`gz_mcp_clinica` não depende mais dele, e as ferramentas de termos moram
nesta ponte.

## O que faz

| Ferramenta | O que faz | Consentimento |
|---|---|---|
| `termos_ler` | Mostra o modelo configurado de cada termo, o envio automático, a versão em uso (texto HTML e anexos editáveis), os campos `{{ }}` usados e os rascunhos pendentes. | não |
| `termo_nova_versao` | Cria um **rascunho** a partir da versão em uso, com a mesma ação "Nova versão" da tela, ou edita um rascunho. Confere os campos `{{ }}` antes de salvar e devolve a diferença. | não |
| `termo_publicar` | Publica o rascunho, com a mesma ação "Publicar" da tela. Os termos novos saem com este texto; os já enviados continuam com o deles. | **sim** |

As regras da tela valem aqui também:

- a versão publicada nunca muda;
- muda-se por nova versão;
- só vale depois de publicar.

Texto com `{{` mal fechado é recusado antes de salvar. Ele quebraria a
geração de todos os termos daquele tipo.

## Os registros mudaram de módulo, não foram recriados

As três `ai.tool` mantêm o **mesmo registro e o mesmo id**. O xmlid passou do
`gz_mcp_clinica` para esta ponte. Apagar e recriar uma ferramenta levaria
junto, em cascata, duas coisas:

- o **consentimento** configurado nela (`ai.consent.tool_id`);
- o **histórico de execução** (`ai.tool.log.tool_id`).

Quem faz a troca:

- o `pre-10-termos_para_ponte.py` do `gz_mcp_clinica` (19.0.4.0.0), no
  upgrade a partir da v83;
- `_gzt_adotar_ferramentas_termos`, chamado no topo de
  `data/termos_tools.xml` a cada instalação ou atualização desta ponte.
  Cobre o banco em que o `gz_mcp_clinica` já estava na 19.0.4.0.0.

## Dependências e instalação

- Depende de `gz_mcp_clinica` e `gz_contratos_clinica`.
- `auto_install: True`: instala sozinha quando os dois estão instalados.
- No deploy do upgrade, entra com `-i gz_contratos_clinica_mcp` explícito,
  porque uma ponte nova não instala durante um `-u`.
- Sem o `gz_contratos_clinica`, a ponte não instala, e as ferramentas de
  termos saem com a atualização do `gz_mcp_clinica`.

## Configuração

Não tem configuração própria:

- o modelo de cada termo continua em Configurações › Termos, do
  `gz_contratos_clinica`;
- o consentimento das ferramentas é o do `gz_mcp`, já configurado e
  preservado.

## Para quem

Quem administra os textos dos termos do convênio por conversa com o
assistente.

## Testes

`tests/test_ferramentas_termos.py`. Cobre:

- as ferramentas registradas e o consentimento;
- ler, criar versão e publicar;
- texto quebrado recusado;
- o pre-10 transfere o xmlid e preserva o consentimento;
- sem o módulo de termos, nada é transferido;
- a ponte adota os xmlids que ficaram no `gz_mcp_clinica`;
- cada ferramenta tem handler no próprio módulo.
