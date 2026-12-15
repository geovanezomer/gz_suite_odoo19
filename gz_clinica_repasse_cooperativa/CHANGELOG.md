# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.

## 19.0.1.0.0 — 2026-11-11 (pacote 0811n, grupo D: cooperativa cobrou × repassou — FIN-7, decisão Q6)

Módulo novo (depende de `gz_clinica` e `account`; `auto_install`). Relatório somente leitura
"Cooperativa: cobrado × receita" em Financeiro › Relatórios (lista agrupada por unidade, cooperativa e mês,
com somas, e pivô):

- cobrado = `gz.clinica.uc.competencia.valor` no mês da competência ("AAAA-MM" ou "MM/AAAA"), na filial que
  atende a cooperativa (`convenio_company_id`);
- receita lançada = linhas confirmadas de conta de receita com a cooperativa como parceiro (mesmo cadastro
  comercial ou mesmo CNPJ), na filial dela — ou em todas, se a cooperativa não tem filial;
- diferença = cobrado − receita; botão na linha abre a UC ou o lançamento;
- regras de empresa próprias (visão SQL não herda): unidade da cooperativa e empresa do lançamento.
