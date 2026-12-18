# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.

## 19.0.1.1.0 — 2026-12-15 (CONC12 rodada 1: decisão do dono)

- Trava **fail-closed**: se a checagem da fila Completar falhar, o item não some mais do checklist
  (como fazia `_gz_contribuir`); volta como "não foi possível conferir" (`versoes.
  verificacao_fechamento_falhou`), bloqueante com a política ligada, informativo sem ela. A falha vai
  para o log. Teste: `test_falha_na_checagem_bloqueia_com_a_politica`.

## 19.0.1.0.0 — 2026-12-15 (CONC12, entrega 1)

Primeira versão. Ponte `auto_install` entre `gz_conciliacao` e `gz_fechamento`: o checklist do mês
ganha o item "Linhas de extrato conciliadas sem produto ou parceiro" (fila Completar da tela
Conciliar), bloqueante só na empresa que ligou "Fechar o mês só com a fila Completar vazia"
(`res.company.gzc_completar_para_fechar`). A regra e os textos são do `gz_conciliacao`
(`services/versoes.verificacao_fechamento`); a ponte só os encaixa, isolada por `_gz_contribuir`.
