# Changelog

Formato conforme `VERSIONAMENTO.md` (`_deploy/VERSIONAMENTO.md`): `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.1.2.1 — 2026-12-15 (CONC12 rodada 2: reauditoria)

PATCH: correções sem mudança de contrato.

- **N1 (P2)** Refazer de um Completar mantém a marca `completar` na versão gravada
  (`versoes._gravar_versao(completar=)`, passado por `refazer`): quem completou não vira autor da linha
  ao desfazer e refazer (decisão do dono: Completar não torna o operador autor).
- **N2 (P3)** Desfazer um Completar grava no lugar, também em lançamento legado (`voltar_versao` passa
  `completar=e_completar(correcao)`): não dispara mais o desfazer + refazer da conciliação legada; só
  devolve os brancos. O Refazer/Desfazer de Completar também não recalcula o parceiro da perna do banco.
- **N3 (P4)** O formulário "Dispensar" (`painel_feita.js`) só fecha quando a dispensa foi gravada
  (`res.feitas`); a recusa mostra o aviso e mantém o formulário aberto com o motivo digitado.
- **N4 (P4)** Testes novos: BUG-12 (aprendizado só quando muda conta, produto ou parceiro) e, no
  `gz_conciliacao_mcp`, `desconciliar_linhas` em linha corrigida (desfazer total).
- Migração da cópia da linha (rodada 1) renomeada de `19.0.1.2.0` para `19.0.1.2.1`: o padrão do
  `gz_addons` exige que a pasta da maior migração case com o manifesto no mesmo MINOR. É idempotente
  (só preenche decisão sem `linha_data`), então roda certo em base que nunca passou pela 1.2.0.

## 19.0.1.2.0 — 2026-12-15 (CONC12 rodada 1: correções da revisão independente)

MINOR: correções e acréscimos. Nenhum contrato da `gzc.api` muda (parâmetro novo `total` opcional e
método novo `dispensar_completar`). Migração `19.0.1.2.0`: cópia da linha nas decisões antigas.

- **BUG-2** Completar não apaga mais os impostos da linha base: gravar produto/conta/parceiro regrava
  `tax_ids` e a analítica atuais junto (`versoes.PROTEGIDOS` em `_comandos`), pois o Odoo 19 recalcula
  `tax_ids` (vazio em `entry`) e a analítica (modelo de distribuição) — vale também para o Corrigir no
  lugar (BUG-9: o que a prévia mostra é o que se grava).
- **BUG-3** Desfazer de correção cuja versão anterior não pode mais ser gravada (conta arquivada ou de
  outra empresa, parceiro apagado/mesclado ou de outra empresa) é RECUSADO com o motivo; só "nada mudou"
  (`versoes.NadaMudou`) registra o desfazer sem gravar.
- **BUG-5 (a)** Apagar o lançamento (`account.move`) de uma linha de extrato com decisão é recusado
  (`models/account_move.py`): voltar a rascunho + apagar levava a linha junto pela cascata e deixava a
  trilha órfã. Mesma regra e texto da linha (`_gzc_exigir_sem_decisao`).
- **BUG-7** Desfazer um Corrigir/Completar restaura o parceiro da perna do banco gravado na versão
  (`parceiro_liquidez_antes`), em vez de recalculá-lo; o Completar passa a gravar esse dado.
- **SEG-8** Parceiro, produto e analítica de outra empresa recusados no Lançar, no Corrigir e no
  Completar: um validador só por assunto em `aplicador` (`validar_conta`, `validar_parceiro`,
  `validar_produto`, `validar_analitica`), chamado pelos três caminhos; `versoes._normalizar` deixou de
  reescrever as checagens. Só o valor que MUDA é validado.
- **BUG-12** Correção só de rótulo/analítica não gera aprendizado negativo/positivo.
- **ENG-6** Regra "linha de natureza" com um dono: `contas.conta_de_natureza` + `contas_de_passagem`,
  usados por `linhas_natureza`, pelo domínio da fila Completar e pela prévia do `simular` (que agora
  também exclui a linha que vai ser casada com um título — antes avisava "vai para Completar" e a fila não
  listava). Textos repetidos viraram dono único: `aplicador.exigir_chave`, `gzc.api._gzc_sumidas`.
- **Decisão do dono (15/12 11:15)**: rendimento de aplicação (`regra_br:rendimento`) também recebe o banco
  do diário como parceiro, pelo mesmo caminho de tarifa/IOF/juros (`preencher.REGRAS_ENCARGO`).
- Testes: `tests/test_conc12.py::TestConc12Revisao` (8 testes, todos vermelhos em `a4943c4`).

**Decisões do dono — 15/12** (mesma versão):
- **SEG-1** Completar não torna quem completou o autor da linha: `versoes.versao_autora` pula as versões
  de Completar; Corrigir (autoria, texto obrigatório e caminho) olha a versão de autoria; lançamento
  legado completado continua indo pelo ciclo. Desfazer o próprio Completar do dia segue permitido.
- **Importação errada**: o Gestor da conciliação desfaz a importação mesmo com linha conciliada e
  desfeita; Operador é recusado (texto sem "procure o administrador"). As decisões guardam cópia da
  linha — campos novos `gzc.decisao.linha_data`/`linha_historico` (+ `valor`), preenchidos no create;
  a migração 19.0.1.2.0 preenche as antigas. A exceção da trava de apagar só vale com o token de
  contexto do `importador.desfazer` (objeto Python, que nenhum RPC forja).
- **Desfazer total** (`aplicador.desfazer(total=True)`, `gzc.api.desfazer(total=...)`): linha corrigida
  volta a Pendentes com o casamento (usado pelo MCP `desconciliar_linhas`).
- **Dispensar com motivo** na fila Completar (Gestor): `gzc.api.dispensar_completar`, `versoes.dispensar`;
  decisão `resultado='dispensada'` na trilha + nota no chatter; campo `account.bank.statement.line.
  gzc_completar_dispensa` tira a linha da fila e da trava do fechamento; desfazer a conciliação limpa.
  Botão "Dispensar com motivo" no painel da linha feita (aba Completar).
- **Trava do fechamento fail-closed**: `versoes.verificacao_fechamento_falhou` (usado pela ponte).
- Testes: `TestConc12DecisoesDono` (4) + `test_importador.test_gestor_desfaz_importacao_com_linha_conciliada_e_desfeita`
  + ponte `test_falha_na_checagem_bloqueia_com_a_politica` + 2 hoot (botão Dispensar). Os 14 testes Python novos
  falham em `a4943c4` (`/home/claude/logs/c12r_vermelho2_1215_114413.log`).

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
