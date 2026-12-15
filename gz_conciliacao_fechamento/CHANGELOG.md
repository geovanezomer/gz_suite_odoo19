# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.

## 19.0.1.0.0 — 2026-12-15 (CONC12, entrega 1)

Primeira versão. Ponte `auto_install` entre `gz_conciliacao` e `gz_fechamento`: o checklist do mês
ganha o item "Linhas de extrato conciliadas sem produto ou parceiro" (fila Completar da tela
Conciliar), bloqueante só na empresa que ligou "Fechar o mês só com a fila Completar vazia"
(`res.company.gzc_completar_para_fechar`). A regra e os textos são do `gz_conciliacao`
(`services/versoes.verificacao_fechamento`); a ponte só os encaixa, isolada por `_gz_contribuir`.
