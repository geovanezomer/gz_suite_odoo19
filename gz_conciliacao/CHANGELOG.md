# Changelog

Formato conforme `VERSIONAMENTO.md` (`_deploy/VERSIONAMENTO.md`): `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.1.1.0 — 2026-12-15 (CONC12: entregas 1 e 2 da proposta de conciliação aceita em 15/12)

MINOR: só acréscimos; nenhum contrato da `gzc.api` muda (parâmetros novos são opcionais). Sem migração:
os campos novos nascem vazios.

**Entrega 1 — Lançar seguro**
- O caso comum se preenche sozinho (`services/preencher.py`): linha de natureza sem produto recebe o
  produto ÚNICO cuja conta é a da linha (`contas.produto_da_conta`, inverso de `conta_do_produto`);
  tarifa, IOF e juros (contas de diferença tarifa/juros e contas das regras prontas `regra_br:tarifa|iof|juros`)
  sem parceiro recebem o banco do diário (campo novo `account.journal.gzc_parceiro_banco_id`, na ficha do
  diário, só Gestor). Vale no Lançar e na baixa de diferença do Casar.
- Fila/aba **Completar** (`gzc.api.fila` aba `completar` e contador): linhas conciliadas cuja linha de
  natureza está sem produto ou sem parceiro (`contas.dominio_natureza_incompleta`). `gzc.api.completar_lote`
  preenche só o que está em branco (caso comum, ou produto/parceiro escolhidos); produto de outra conta não
  é forçado. Cada preenchimento é uma versão (`gzc.decisao` `corrigida`) com nota no chatter.
- Política por empresa `res.company.gzc_completar_para_fechar` (Definições › Conciliação): com ela ligada, o
  fechamento do mês (ponte nova `gz_conciliacao_fechamento`) recusa fechar com a fila Completar do mês.
- Prévia "O que vai ser gravado" na aba Lançar: `simular` devolve produto, parceiro, `natureza` e `falta`
  por linha, e o parceiro do banco do plano.
- Aba Feitas mostra o que foi gravado (conta, produto, parceiro, débito/crédito), quem, quando (hora da
  filial) e canal (`detalhe.feita`).
- Linha de extrato com decisão não se apaga mais (achado 9): recusa clara com quem fez a última decisão.

**Entrega 2 — Corrigir e desfazer**
- `gzc.api.corrigir_previa` / `corrigir`: conta, produto, parceiro, analítica e descrição das linhas de
  natureza. No lugar (mesmo lançamento, mesmo número) quando foi esta tela que lançou, sem imposto e
  diário sem hash; senão desfaz + refaz no mesmo savepoint (ainda o mesmo número). Lançamento já selado por
  hash: recusa. Antes → depois na nota "correção" do chatter.
- Desfazer com um botão: se a versão vigente é uma correção, volta à anterior (a linha continua
  conciliada); senão, volta a Pendentes. `gzc.api.refazer` (aviso de alguns segundos com "Refazer").
- Linha do tempo das versões (`gzc.decisao`: `resultado='corrigida'`, `decisao_anterior_id`,
  `gravado_json`), com a desfeita riscada. Nenhum histórico paralelo.
- Motivo em 4 opções de um toque (conta ou produto errado, parceiro errado, título errado, lançado em
  dobro); texto livre obrigatório só ao mexer no que é de outra pessoa, de outro dia, automático ou sem
  histórico (Gestor). Operador corrige/desfaz só o próprio do dia LOCAL DA FILIAL (achado 10:
  `contexto.hoje_unidade` chama `gz_base.hoje.hoje`); a recusa diz quem fez e quando.
- Enter na aba Feitas pede o motivo antes de desfazer (antes desfazia direto com texto fixo).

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
