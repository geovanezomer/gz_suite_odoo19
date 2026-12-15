# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.1.0.0 — 2026-10-13 (módulo novo: ferramentas de termos pela ponte)

Módulo novo, uma ponte `auto_install` entre `gz_mcp_clinica` e
`gz_contratos_clinica`. Vem do upgrade clínico (tarefa A4) e aplica a
decisão D17.

### O que entra

- **`models/mcp_termos.py`**: as três ferramentas `termos_ler`,
  `termo_nova_versao` e `termo_publicar`. O código veio do `gz_mcp_clinica`
  sem mudança de comportamento.
- **`data/termos_tools.xml`**: os registros `ai.tool` com os **mesmos
  xmlids** de antes (`tool_termos_ler`, `tool_termo_nova_versao`,
  `tool_termo_publicar`). `termo_publicar` continua exigindo consentimento.
- **`_gzt_adotar_ferramentas_termos`**: um `<function>` no topo do XML,
  antes dos registros. Passa para a ponte o xmlid que ainda estiver no
  `gz_mcp_clinica`. Assim o `<record>` atualiza o registro existente, em vez
  de criar outro. É idempotente e feito em SQL, porque o ORM não troca o
  módulo de um xmlid.

### Por que transferir, e não recriar

`ai.consent.tool_id` e `ai.tool.log.tool_id` têm `ondelete="cascade"`.
Apagar a ferramenta apagaria o consentimento configurado em produção e o
histórico de uso. A transferência mantém o mesmo id.

### Mudanças que a equipe vai notar

Nenhuma no uso: as ferramentas de termos respondem igual, com o
consentimento preservado. O que muda é o módulo dono delas. O efeito
prático está no `gz_mcp_clinica`: a agenda no assistente passa a funcionar
sem o módulo de termos.

### Testes

`test_ferramentas_termos.py`:

- o comportamento das ferramentas, que veio do `gz_mcp_clinica`;
- os xmlids moram na ponte;
- cada ferramenta tem handler no próprio módulo;
- o pre-10 transfere e preserva o consentimento;
- sem o módulo de termos, nada é transferido;
- a ponte adota o que ficou para trás.
