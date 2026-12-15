# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`. (Histórico anterior a 19.0.1.0.4 nos
commits do repositório.)

## 19.0.1.0.5 — 2026-12-15 (CONC12 rodada 2)

- Só testes: `desconciliar_linhas` em linha corrigida volta a Pendentes (guarda do `total=True`).

## 19.0.1.0.4 — 2026-12-15 (CONC12 rodada 1: decisão do dono)

- `desconciliar_linhas` (fase aplicar) pede ao `gzc.api.desfazer` o desfazer **total** (`total=True`):
  linha de extrato corrigida volta a Pendentes junto com o casamento, em vez de voltar à versão anterior
  enquanto o gateway descasava a fatura (fatura em aberto com o extrato em Feitas). A regra mora no
  dono (`gz_conciliacao/services/aplicador.desfazer`); o adaptador só passa o parâmetro.
