# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.7.0.0 — 2026-11-11 (pacote 0811n, grupo C: FIN-4 + FIN-9, decisão do dono Q5)

MAJOR (muda o contrato do "Fechar": passa a travar a contabilidade inteira). **Migração**
`19.0.7.0.0/post-migrate.py`: grava a trava global até o fim do último mês já fechado de cada empresa
(com extrato aberto no período o Odoo recusa: a empresa fica sem ela, nota na competência, log).
- **FIN-4**: fechar grava também `fiscalyear_lock_date` (a trava global do Odoo 19, reversível) no
  último dia do mês — extrato, caixa, diversos e folha (diários bank/cash/general) deixam de aceitar
  data no mês fechado (o Odoo muda a data para o primeiro dia aberto ou recusa). Antes só
  `sale/purchase_lock_date`, que valem só para venda/compra. Grava direto em `res.company` (o
  assistente `account.lock.date` do base_accounting_kit não tem a trava global e não está nas
  dependências). Se a trava falhar, a competência não fecha. Nunca `hard_lock_date`.
- Nova verificação bloqueante "Extrato de meses anteriores não conciliado": o Odoo recusa a trava
  global com extrato aberto até a data (`_validate_locks`); o checklist diz antes, em português.
- **FIN-9**: reabrir só o último mês fechado ("Reabra antes Setembro/2026…"); o mês era comparado
  como texto ("9" > "10") — reabrir outubro destravava setembro. Fechar e reabrir são do
  administrador da contabilidade (`account.group_account_manager`, regra no modelo e no botão).
- Texto do botão corrigido (dizia "Não trava lançamentos por si"). Saiu o teste
  `test_fechar_nao_trava_lancamentos` (afirmava o comportamento antigo).

## 19.0.6.6.0 — 2026-10-09

* **C27** — a verificação "transferência entre estabelecimentos sem
  contrapartida" soma TODAS as contas de trânsito (a de cada empresa e as
  "Transferência de liquidez"), não a primeira encontrada.

## 19.0.6.3.2 — 2026-08-29 (parte C)

PATCH.

### Corrigido

- `_compute_arquivo_mensal_id` e `_compute_fechamento_id` faziam
  `search` DENTRO do laço — uma consulta por linha, e compute roda a
  cada leitura da lista. Agora uma busca para o conjunto, distribuída
  por (empresa, ano, mês), que é a chave que a constraint de unicidade
  já garante ser única.

---

## 19.0.6.3.2 — estado em 29/08/2026

Primeira entrada. O `VERSIONAMENTO.md` §4 exige `CHANGELOG.md` por
módulo desde a Fase 0, e nenhum dos 24 módulos tinha o arquivo — a
auditoria de 29/08/2026 registrou isso como pendência.

O histórico anterior a esta data não é reconstituído: a versão instalada
no banco governa a execução de migrações, e inventar entradas passadas
daria a impressão de um registro que não existiu. A política vale **a
partir daqui**.

Alterado nesta data: `_compute_arquivo_mensal_id` e
`_compute_fechamento_id` deixaram de fazer `search` dentro do laço. Eram
uma consulta por linha, e compute roda a cada leitura da lista.
