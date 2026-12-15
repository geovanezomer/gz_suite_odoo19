# Changelog

Formato conforme `VERSIONAMENTO.md` (`_deploy/VERSIONAMENTO.md`): `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.1.0.18 — 2026-12-15 (obra ARQ, limpeza 1)

PATCH. Sem migração, sem efeito externo observável.

- Limpeza: remove `IndiceCandidatos.da_raiz` sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).

## 19.0.1.0.17 — 2026-11-12 (pacote 0811r, grupo B1: Definições com o rápido à mostra e o avançado recolhido)

Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Settings › Accounting › Bank Reconciliation: tolerances and windows, immaterial difference, ready and batch,
  circuit breaker thresholds and intercompany pairs in developer mode; company short code, difference accounts
  and ready-made rules stay visible, and so does the "breaker tripped" warning. New "Advanced" setting with the
  "Show advanced settings" link (pt_BR: "Mostrar o avançado").

## 19.0.1.0.16 — estado em 12/11/2026 (pacote B3, ARQ-2)

Primeira entrada. O verificador de versão × CHANGELOG (`gz_base/lint.py`, teste
`gz_base:TestCatracas.test_versao_do_manifesto_igual_ao_changelog`) achou o módulo sem o arquivo.

O histórico anterior não é reconstituído: a versão instalada no banco governa as migrações, e
inventar entradas passadas daria a impressão de um registro que não existiu. A política vale a
partir daqui. Sem alterações de código nesta data.
