# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.2.2.1 — 2026-08-29

PATCH — correção de segurança.

### Corrigido

- **O webhook aceitava requisição sem cabeçalho de token.**
  `headers.get(...)` devolve `None` quando ausente, e o domínio virava
  `IS NULL`, casando com qualquer provider de token vazio — que é como o
  módulo NASCE (`state=disabled`, e a constraint do token só vale para
  `enabled`/`test`). O caminho seguia até marcar transação como recebida
  e postar o `account.payment`. Agora recusa antes de buscar, e exige
  provider ativo.
- **Busca por `reference` ganhou filtro de `provider_code`.** A
  referência é da transação do Odoo e não é exclusiva do Asaas: um
  gatilho alcançava transação de outro provedor.
- **`rollback` antes do 500.** A escrita parcial commitava junto com a
  resposta de erro, e a retentativa do Asaas reprocessava por cima —
  anulando o propósito de apagar o registro de idempotência.

### Testes

- `tests/test_webhook_autenticacao.py`.
