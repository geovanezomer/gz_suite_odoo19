# Revisão independente — CONC12 (conciliação: lançar seguro, Completar, Corrigir, Desfazer por versão)

Ramo `arq_conc12` × `main` (produção), 3 commits (e7fdbed, 492e288, a4943c4), 46 arquivos.
Papéis: BUG + SEG + ENG (gz-conselho §3, §9.1, §9.2, §9.5). Análise **estática**: não rodei o
Odoo nem os testes (runner ocupado). Rodei só o verificador de duplicação (read-only). Fonte do
Odoo conferida em `/opt/odoo19/src` (19.0). Formei a opinião sem ler o relatório do implementador.

## Veredito: **NÃO APTO** (por pouco: as correções são pequenas)

| Severidade | Qtde |
|---|---|
| P0 | 0 |
| P1 | 1 |
| P2 | 5 |
| P3 | 6 |
| P4 | 2 |

O núcleo do dinheiro aguentou: corrigir "no lugar" só toca as linhas de natureza e nunca valor,
data ou item casado; o "ciclo" roda dentro de savepoint, confere a perna do banco e o saldo de
cada título; período bloqueado, hash, transferência e outra empresa são recusados. O que
impede a instalação é uma burla de permissão (P1) e três caminhos em que a trilha (`gzc.decisao`)
passa a dizer uma coisa e o livro outra (P2 2, 3 e 4).

---

### SEG-1 · P1 · Completar transfere a autoria da linha: o operador passa a corrigir obra alheia e antiga, e lançamento legado vira "no lugar"
- **Onde:** `gz_conciliacao/services/versoes.py:730-739` (`completar` grava `resultado='corrigida'`, `canal='ui'`, `user_id`=quem completou), `versoes.py:85-90` (`propria_do_dia` olha só a versão vigente), `versoes.py:203` (`caminho`: legado só se `not versao or canal=='legado'`), `api/gzc_api.py:1116` (`completar_lote` não chama `exigir_autoria`).
- **Evidência:** `corrigir` → `exigir_autoria(env, linha, versao)` com `versao = _ultima_decisao_efetiva` (`aplicador.py:296`), que conta `'corrigida'` (`RESULTADOS_VERSAO`). A versão de Completar é do operador, de hoje, canal `ui` → `propria_do_dia` = True → nenhuma recusa, nenhum texto livre. `auditoria.registrar_decisao` força `user_id = env.uid` (`auditoria.py:71`).
- **Repro:** operador O2; linha conciliada por O1 em setembro (período aberto) cuja linha de natureza está sem parceiro (é o caso comum da fila: ≈1.010 linhas set–nov). (1) `gzc.api.completar_lote([id], 'k1', partner_id=X)` → ok; (2) `gzc.api.corrigir(id, [{aml_id, account_id: outra}], 'conta', 'k2')` → grava, sem texto. Em linha conciliada fora da tela (sem decisão), o passo 1 também faz o passo 2 sair `no_lugar` em vez de `ciclo`.
- **Consequência:** a regra "operador só mexe no que fez hoje; o resto, só o gestor, com texto" deixa de valer para qualquer linha da fila Completar. Conta, produto e parceiro de lançamentos antigos de outra pessoa mudam sem o gestor e sem justificativa livre (fica só o motivo de um toque).
- **Correção (gz_conciliacao/services/versoes.py):** a autoria e o caminho devem olhar a última versão que **não** seja de Completar: em `propria_do_dia`/`exigir_autoria` e em `caminho`, pular decisões com `rateio_json.completar` (ou um `resultado` próprio, p.ex. `'completada'`, fora de `RESULTADOS_VERSAO` para fins de autoria). Teste: O2 completa linha de O1 e é recusado ao corrigir.
- **Falso positivo:** se o dono decidir que completar uma linha a torna "do operador" para todos os fins (ver Decisões, 1).

### BUG-2 · P2 (P1 se existir extrato conciliado com imposto) · Completar apaga os impostos da linha base
- **Onde:** `versoes.py:726-727` (`write({'line_ids': _comandos(mudancas)})` só com `product_id`), `versoes.py:690` (completar só recusa `inalterable_hash`; não consulta `caminho`).
- **Evidência:** Odoo 19 `account_move_line.py:957-965`: `_compute_tax_ids` depende de `product_id`; com produto, `line.tax_ids = _get_computed_taxes()`, que devolve `False` para `is_entry()` (`:988`). Em lançamento postado, `_sync_tax_lines` pula (`account_move.py:3406`) e `_sync_unbalanced_lines` também (`:3254`): a linha de imposto fica, a base perde `tax_ids`. O caminho Corrigir não sofre (no lugar exige "sem imposto"; o ciclo regrava `tax_ids` explícito, `versoes.py:514`).
- **Repro:** lançamento de extrato com uma base com `tax_ids` (criado por regra nativa ou `lancamento_editar`) e sem produto → `completar_lote` → `tax_ids` da base vazio; `tax_tag_ids` e linha de imposto intactos.
- **Consequência:** base e imposto desamarrados: relatório de impostos sem base, e qualquer volta a rascunho depois remove a linha de imposto e desequilibra o lançamento.
- **Correção:** em `completar`, recusar (pular com motivo) lançamento com imposto, como `caminho` faz; ou gravar `tax_ids` atual junto (`Command.set`) para proteger o campo.
- **Falso positivo:** nenhuma linha de extrato conciliada tem imposto em produção (o módulo não cria: `regras.py:387`). Premissa a confirmar pelo MCP.

### BUG-3 · P2 · Desfazer de correção "dá certo" sem mudar nada quando a versão anterior não é mais gravável
- **Onde:** `versoes.py:598-602`.
- **Evidência:** `try: _normalizar(...); difere = True / except UserError: difere = False  # the lines already are as before`. Mas `_normalizar` lança `UserError` também por parceiro inexistente (`:268`), conta arquivada ou de outra empresa (`:241`), conta agora técnica (`:246`), produto de outra empresa (`:258`). Todos viram "já está como antes" e grava-se uma decisão `desfeita` sem tocar no lançamento.
- **Repro:** corrigir parceiro A→B; mesclar A em C (Playbook 11, limpeza de cadastro apaga A); Desfazer → `feitas=[linha]`, linha do tempo risca a correção, lançamento continua com B.
- **Consequência:** a trilha diz "voltou à versão 1" e o livro está na versão 2. A próxima correção parte de um "antes" falso; o gestor confia numa tela que mente.
- **Correção:** distinguir "nada mudou" (código/flag próprio de `_normalizar`) dos demais erros; nos demais, recusar o desfazer com a mensagem do erro.
- **Falso positivo:** nenhum; o comentário do código mostra que só o primeiro caso era pretendido.

### BUG-4 · P2 · `desconciliar_linhas` (MCP) em linha corrigida só volta a versão e depois o gateway descasa o título
- **Onde:** `gz_conciliacao/services/aplicador.py:1448` (Undo de correção → `voltar_versao`, a linha segue conciliada) chamado por `gz_conciliacao_mcp/models/ai_tool_conciliacao.py:537`, seguido de `super()` → `gz_mcp/models/mcp_conciliacao_linhas.py` `_gz_desconciliar_aplicar` (`grupo.remove_move_reconcile()`).
- **Evidência:** antes do CONC12 o `gzc.api.desfazer` apagava as contrapartidas (undo nativo) e o `grupo.exists()` do gateway as perdia. Agora, numa linha cuja versão vigente é correção, as contrapartidas ficam; o gateway desfaz o casamento delas com a fatura; o adaptador devolve `linhas_extrato_desfeitas=[id]`.
- **Repro:** casar extrato × fatura com diferença; corrigir a conta da diferença na tela; pelo MCP `desconciliar_linhas` (token) nas linhas do grupo.
- **Consequência:** fatura volta a "em aberto" (aparece para pagar de novo) enquanto o extrato segue em Feitas com a perna em fornecedores sem casamento; trilha diz "versão anterior". Risco de pagar duas vezes; contorno manual pela tela.
- **Correção:** no adaptador (`gz_conciliacao_mcp`), pedir desfazer **total** (parâmetro explícito, p.ex. `ate_pendentes=True`, que repete o Undo até não haver versão) ou recusar linha com versão corrigida até a entrega 3.
- **Falso positivo:** se ninguém usar `desconciliar_linhas` em linha corrigida antes da entrega 3 (premissa operacional).

### BUG-5 · P2 · "Proibir apagar linha com decisão" tem furo pela cascata e trava o desfazer da importação sem saída
- **Onde:** `gz_conciliacao/models/account_bank_statement_line.py:95-115`; `services/importador.py:868-869`.
- **Evidência:** (a) `account.bank.statement.line.move_id` é `ondelete='cascade'` (Odoo `account_bank_statement_line.py:26-29`) e o `unlink` do ORM não chama `@api.ondelete` de filhos de cascata (`orm/models.py:4200+`): voltar o lançamento a rascunho e apagar o `account.move` (tela de Lançamentos, MCP `move_rascunho` + `move_apagar`/`delete_record`) apaga a linha no banco e deixa as decisões órfãs — o achado 9 continua aberto por esse caminho. (b) No sentido oposto, `importador.desfazer` só recusa linha conciliada; linha conciliada **e desfeita** (decisões `aceitou`+`desfeita`) agora derruba o desfazer da importação inteira. O hook não isenta ninguém (nem `env.su`), mas a mensagem manda "pedir ao administrador".
- **Repro:** (a) `move.button_draft(); move.unlink()` no lançamento de uma linha com decisão → linha some, `gzc.decisao.statement_line_id` = NULL. (b) importar OFX no diário errado, conciliar e desfazer uma linha, "Desfazer importação" → UserError, para sempre.
- **Consequência:** (a) trilha órfã (o que a entrega queria fechar); (b) extrato importado no diário errado fica no saldo do banco sem caminho na interface, nem para o admin.
- **Correção:** (a) `@api.ondelete` em `account.move` (no `gz_conciliacao`) recusando lançamento com `statement_line_ids` que tenham decisão; (b) decisão do dono (Decisões, 2); no mínimo corrigir o texto da recusa.
- **Falso positivo:** (b) se o dono quiser exatamente "nunca, nem importação errada".

### ENG-6 · P2 · Duplicação nova (o verificador reprova) e a regra "linha de natureza" em três donos
- **Onde:** verificador `arq_verificador/gz_base/lint.py --linha-de-base`: grupos novos no `gz_conciliacao` [4] `gzc_api.py:1123`, [7] `versoes.py:405` × `gzc_api.py:197`, [8] `versoes.py:268` × `aplicador.py:602`. Regra de natureza: `contas.py:91` (filtro), `contas.py:111` (domínio) e `simulacao.py:197-201` (terceira versão, sem excluir linha casada nem a transitória do diário).
- **Evidência:** saída do lint: "duplicação nova: 8 grupo(s)" (3 são deste ramo). `_normalizar` (`versoes.py:236-271`) reescreve as checagens de conta/parceiro/produto de `_Aplicacao._validar_conta`/`_parceiro` em vez de chamá-las.
- **Repro:** casar extrato com adiantamento em conta `asset_current` reconciliável sem produto: a prévia avisa "vai para Completar" (`simulacao`), a fila não a lista (o domínio exclui linha casada).
- **Consequência:** regra 6 da casa (duplicação nova reprova); a prévia promete o que a fila não faz. Pela regra 3 da casa, respostas diferentes em produção podem subir para P1 — aqui só no texto de aviso, por isso P2.
- **Correção:** `simulacao` decide "natureza" pela mesma função de `contas` (extrair um predicado por conta usado pelo filtro, pelo domínio e pela prévia); `_normalizar` chama os validadores do aplicador; textos repetidos viram constante/função única.
- **Falso positivo:** se os 3 grupos já estiverem na linha de base de outro ramo a integrar.

### P3

**BUG-7 · P3 · Desfazer o Completar pode limpar o parceiro da perna do banco.** `versoes.py:316-324`: o parceiro do banco é *recalculado* (segue a natureza se eram iguais) em vez de restaurado de `rateio_json.parceiro_liquidez_antes`. Completar não toca a perna do banco; se ela já tinha o banco como parceiro e a natureza recebeu o banco, o Desfazer limpa as duas. Correção: em `voltar_versao`, restaurar `parceiro_liquidez_antes`. Falso positivo: perna do banco vazia antes.

**SEG-8 · P3 · Parceiro (e analítica) de outra empresa aceitos em Corrigir/Completar.** `versoes.py:262-271`, `:272-280`, `:694`: só `exists()`; `account.move.line.partner_id` não tem `check_company` (Odoo `account_move_line.py:154-159`). Gera "inconsistência de empresa" (regra das 5 empresas). Defeito já existente no aplicar (`aplicador.py:597`), agora em mais dois caminhos. Correção: um validador único de parceiro/analítica por empresa no aplicador, chamado pelos três.

**BUG-9 · P3 · Trocar parceiro/produto/conta recalcula a analítica pelo modelo de distribuição, fora da prévia.** Odoo `_compute_analytic_distribution` depende de `account_id, partner_id, product_id` (`account_move_line.py:1261-1274`); `_comandos` não grava `analytic_distribution` quando não mudou. O "depois" gravado é real (o Desfazer volta), mas a prévia não mostra. Correção: incluir a analítica atual nos comandos.

**ENG-10 · P3 · Trava do fechamento é "fail-open" e não tem dispensa.** `gz_conciliacao_fechamento/models/gz_fechamento_mes.py:21-23` via `_gz_contribuir` (`gz_base/models/gz_extensao.py:122-128`): se a verificação falhar, o item some e o mês fecha. E linha que pela regra 4 pode ficar sem parceiro (999999, motivo no chatter) nunca sai da fila → com a política ligada o mês não fecha. Política desligada: o item aparece informativo (não bloqueia) — conferido. Outra empresa: domínio filtra `company_id` e diários da empresa (`contas.py:111-129`) — conferido.

**ENG-11 · P3 · `gz_base` importado sem dependência.** `services/contexto.py` (`try: from odoo.addons.gz_base.hoje import …`): o comportamento depende de o arquivo existir no addons path, não de o módulo estar instalado; integração deveria morar numa ponte (regra 2). Funciona na Convsul; registre ou mova para ponte.

**BUG-12 · P3 · Correção só de rótulo/analítica ensina errado.** `versoes.py:476-477` registra `desfez` + `aplicou` para toda correção: o padrão certo (conta não mudou) ganha evento negativo. Registrar aprendizado só quando conta/produto/parceiro mudam.

**UX-13 · P3 · Mensagem do bloqueio manda "pedir ao administrador", que também é bloqueado.** `account_bank_statement_line.py:113`.

### P4
- **ENG-14:** testes que passam no código antigo: `test_produto_ambiguo_nao_e_adivinhado`, `test_despesa_comum_nao_leva_o_banco` (no antigo não havia preenchimento). Válidos como guarda, mas não provam a mudança. Faltam testes para SEG-1, BUG-2, BUG-3, BUG-4, BUG-5(a).
- **ENG-15:** `_gzc_completar_ids` roda a busca histórica em toda carga da fila (domínio + contador, `gzc_api.py:264-278`, `:427`). Hoje é pequeno; vale um teto ou cache por requisição.

---

## O que aguentou
- **No lugar não mexe em dinheiro:** só `account_id, product_id, partner_id, analytic_distribution, name` das linhas de natureza (`versoes.py:47`, `:227`); débito/crédito intactos; linha casada, transitória, banco, receber/pagar e contas técnicas excluídas (`contas.py:91-108`) e destino recusado (`versoes.py:243-249`). Estado do lançamento conferido após o write.
- **Condições do no lugar:** decisão da tela (não legado), sem `tax_ids`/`tax_line_id`, diário sem `restrict_mode_hash_table`; com `inalterable_hash` tudo recusado (`versoes.py:195-209`). (Ressalva: SEG-1 contorna "criado pela tela".)
- **Ciclo atômico:** `corrigir` abre savepoint (`versoes.py:418`) com `_travar` e `_reservar_clique`; perna do banco conferida após o undo nativo (`:494-497`); `_gravar` confere soma zero; `_pos_condicao` confere banco movido uma vez, linha conciliada e o saldo residual de cada título igual ao de antes (`aplicador.py:1264-1293`). Impostos do ciclo: `tax_ids`/tags/`tax_repartition_line_id` regravados explicitamente e o `_sync_tax_lines` pula postado (Odoo `account_move.py:3406`) — sem linha de imposto em dobro.
- **Período, empresa, transferência:** `_exigir_periodo_aberto` (fiscal + hard) antes de corrigir/completar; `_exigir_periodo_desfazer` no Undo; `_linha_da_empresa` confere a empresa antes de qualquer gravação; `sudo()` só para ler `company_id`; transferência/intercompany recusados (`versoes.py:386`).
- **Cadeia de versões:** `_ultima_decisao_efetiva` com conjunto de desfeitas (`aplicador.py:296-314`): v0 → C1 → C2; Desfazer volta a C1, depois v0, depois Pendentes — conferido à mão. Refazer só do próprio desfazer, ≤ 10 min, última decisão da linha, empresa conferida (`gzc_api.py:1082-1095`, `versoes.py:615-650`).
- **Dia da filial:** dono único `gz_base.hoje.hoje/agora` (`contexto.py`); o teste `test_dia_e_o_da_filial_nao_o_do_navegador` falha no código antigo (usuário em UTC, 12:00 UTC).
- **Operador × gestor:** recusa diz quem e quando; gestor em obra alheia exige texto livre; operador não desfaz várias linhas (sem mudança).
- **Preenchimento:** `produto_da_conta` só aceita **um** produto ativo, da empresa ou compartilhado, cuja conta (`conta_do_produto`) é a conta da linha; ambíguo → nada (`contas.py:62-82`). Parceiro do banco por diário com `check_company=True`; só para contas de tarifa/juros/IOF da empresa (`preencher.py:30-41`). Rótulo não é sobrescrito ao gravar produto em diário bancário (Odoo `_compute_name`, `account_move_line.py:563-600`: `get_name` vazio fora de compra/venda).
- **Histórico único:** versões são `gzc.decisao` (`decisao_anterior_id`, `gravado_json`), imutáveis (`gzc_decisao.py:105-131`); chatter é nota, não fonte.
- **Bloqueio de apagar:** cobre `unlink` direto, RPC e MCP `unlink_record/delete_record` em `account.bank.statement.line` (ORM). Furo só na cascata (BUG-5).

## O que não julguei
- Nada foi executado no Odoo (runner ocupado): todos os repros são estáticos, com âncora no código; os testes do ramo não foram rodados por mim.
- Front (OWL `painel_feita`, `conciliar_model.js`, tours, teclado/Enter), i18n e textos ao usuário além dos citados.
- `verificar.py`, `auditar_odoo.py`, `detectar_colisoes.py`: não rodei (só o verificador de duplicação).
- Premissas de produção não conferidas pelo MCP: existência de extrato conciliado com imposto (BUG-2), linhas legadas com `payment_ids` (o ciclo as apagaria e recusaria — seguro, mas sem caminho), modelos de distribuição analítica ativos (BUG-9), se o hash é calculado ao postar nos diários bancários.
- Ponte com `gz_mcp` além do `desconciliar_linhas` (entrega 3 ainda não feita, fora do escopo).

## Decisões para o dono
1. **Completar conta como "obra do operador"?** Recomendo que não: completar preenche branco, não assume a linha (corrige SEG-1).
2. **Importação errada com linha já conciliada e desfeita:** permitir que o gestor desfaça a importação (as decisões ficam com cópia de data/valor/histórico da linha) ou manter proibido e oferecer outro caminho (estornar no diário)?
3. **Fila Completar × regra 4:** criar "dispensar com motivo" (999999, rendimento sem parceiro identificável) antes de ligar `gzc_completar_para_fechar` em alguma empresa.
4. **MCP `desconciliar_linhas` até a entrega 3:** desfazer total (voltar a Pendentes) ou recusar linha corrigida.
5. **Trava do fechamento fail-open:** aceitar (padrão do `_gz_contribuir`) ou tornar este item "fail-closed" quando a política estiver ligada.
