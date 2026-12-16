# CONC12 — Conciliação, entregas 1 e 2 (+ "Já") — relatório

Ramo `arq_conc12` (base `main` = produção 0811z10), worktree `/home/claude/wt/arq_conc12`.
Commits: `e7fdbed` (código, testes, i18n, docs) + `492e288` (relatório/ajuste final).
Versões: **gz_conciliacao 19.0.1.0.17 → 19.0.1.1.0** (MINOR); **gz_conciliacao_fechamento 19.0.1.0.0** (ponte nova, `auto_install`).

## 1. Conferência dos achados no código de `main`

| # | Achado | Confere? | Onde (main) |
|---|---|---|---|
| 1 | Corrigir não existe na tela; Feitas só "Conciliada por" + Desfazer | Sim | `static/src/conciliar/painel_linha.xml:43–51` |
| 2 | Desfazer usa o nativo, a linha volta a Pendentes, sem "versão anterior" | Sim | `services/aplicador.py:1439` (`action_undo_reconciliation`), Odoo `account_bank_statement_line.py:484` (no 19.0 atual; a proposta cita 459) |
| 4 | Produto×conta só conferido com produto | Sim | `services/aplicador.py:951–966` |
| 5 | `simular` existe e só serve à diferença | Sim | `api/gzc_api.py:696`; JS `conciliar_model.js` `simular()` retorna cedo fora de Casar |
| 7 | Feitas não mostra o gravado; `gzc.decisao` já tem rateio/sugestão/canal/usuário | Sim | `models/gzc_decisao.py` |
| 9 | Apagar a linha deixa decisões órfãs | Sim | `models/gzc_decisao.py:35` (`ondelete='set null'`) |
| 10 | "Mesmo dia" do operador no fuso do usuário | Sim | `services/aplicador.py:1403` |
| 3, 6, 8 | (entregas 3/4) | não tocados | — |

**"Conta a pagar em aberto" do 20 — o 19 NÃO tem o defeito.** Teste `TestConc12ContaAPagar.test_casar_desfazer_refazer_reabre_e_quita` (fatura de fornecedor real, `in_invoice`): no `main` a parte casar → `payment_state` pago → desfazer → `not_paid` com saldo 100 passou; o teste só cai no `main` em `versoes.refazer` (não existia). No ramo: casar → pago; desfazer → `not_paid`; refazer → pago de novo. Também a correção pelo caminho desfaz+refaz (`test_corrigir_diferenca_em_ciclo_mantem_conta_quitada`) devolve a fatura quitada e o banco movido uma vez.

## 2. Achado → mudança → arquivo:linha → teste

| Achado / pedido | Mudança | Arquivo:linha (ramo) | Teste (vermelho no main → verde) |
|---|---|---|---|
| 9 / "Já" | Linha de extrato com decisão não se apaga (nem sudo); recusa diz data, histórico, nº de decisões e quem fez a última | `models/account_bank_statement_line.py:95` | `test_conc12.TestConc12Entrega1.test_apagar_linha_com_decisao_recusado`; `test_modelos.TestDecisaoImutavel.test_linha_com_decisao_nao_se_apaga` (substitui `test_decisao_sobrevive_a_linha_apagada`, que afirmava o defeito) |
| E1: produto vem da conta | `contas.produto_da_conta` (inverso de `conta_do_produto`, mesma fonte: conta do produto, senão da categoria; só com UM candidato) chamado no Lançar e na baixa de diferença | `services/contas.py:62`; `services/preencher.py:48`; `services/aplicador.py:1004`, `:946` | `test_produto_vem_da_conta`, `test_diferenca_baixada_ganha_produto_da_conta`; `test_produto_ambiguo_nao_e_adivinhado` (negativo, verde nos dois) |
| E1: tarifa/IOF/juros → banco | Não existia no código nenhuma ligação diário→parceiro do banco (`res.bank` não é `res.partner`; produção tem o parceiro 2839 BANCO SANTANDER solto). Campo novo `account.journal.gzc_parceiro_banco_id` (ficha do diário, Gestor/admin). Encargo = contas de diferença tarifa/juros pagos/recebidos + contas das regras prontas `regra_br:tarifa|iof|juros` | `models/account_journal.py:14`; `services/preencher.py:30–60`; `services/aplicador.py:1006` | `test_tarifa_leva_o_banco_como_parceiro`, `test_tarifa_da_regra_br_leva_o_banco`; `test_despesa_comum_nao_leva_o_banco` (negativo) |
| E1: prévia "O que vai ser gravado" | `simular` devolve produto, parceiro (inclusive o da perna do banco do plano), `natureza`, `falta` e aviso "vai para Completar"; aba Lançar mostra a tabela | `services/simulacao.py` (bloco CONC12); `static/src/conciliar/aba_lancar.xml`, `conciliar_model.js` `_simularLancar` | `test_previa_mostra_produto_parceiro_e_falta` |
| E1: fila Completar | Aba/contador `completar` (`contas.dominio_natureza_incompleta`), `gzc.api.completar_lote` (só preenche vazio; produto de outra conta não é forçado), versão `corrigida` + chatter | `api/gzc_api.py:270`, `:1116`; `services/versoes.py:679`; `services/contas.py:91,111`; JS `abas_fila.js`, `barra_lote.*`, `painel_feita.*` | `test_fila_completar_e_lote` |
| E1: política de fechamento | `res.company.gzc_completar_para_fechar` + Definições; item do checklist em `gz_conciliacao` (`versoes.verificacao_fechamento`), plugado pela ponte `gz_conciliacao_fechamento` no gancho existente `gz.fechamento.mes._gz_verificacoes` com `_gz_contribuir` | `models/res_company.py:103`; `services/versoes.py:745`; `gz_conciliacao_fechamento/models/gz_fechamento_mes.py` | `test_verificacao_do_fechamento`; `gz_conciliacao_fechamento:TestPonteFechamento.test_item_no_checklist_e_politica` |
| 7 / E1: Feitas detalhada | `detalhe.feita`: linhas gravadas (conta, produto, parceiro, D/C), quem, quando (hora da filial), canal, versões, permissões, motivos | `api/gzc_api.py:545`; `services/versoes.py:139`; `static/src/conciliar/painel_feita.*` | `test_feitas_mostra_o_que_foi_gravado`; hoot "Done tab — Enter asks the one-tap reason" |
| 1 / E2: Corrigir | `corrigir_previa`/`corrigir`: conta, produto, parceiro, analítica, descrição das linhas de natureza. Caminho `no_lugar` (lançado por esta tela, sem imposto, diário sem hash) ou `ciclo` (desfaz nativo + reconstrói com `_gravar`/`_conciliar`/`_pos_condicao` do aplicador, mesmo savepoint, mesmo número). Selado por hash: recusa. Nota "correção" antes → depois no chatter. Produto×conta: um dono só (`aplicador.aviso_produto_conta`) | `services/versoes.py:195,398,430,483,530`; `services/aplicador.py:215`; `api/gzc_api.py:1098,1105` | `TestConc12Corrigir.*` (no lugar, hash, transferência, conta de passagem, período bloqueado); `test_corrigir_diferenca_em_ciclo_mantem_conta_quitada`; hoot "Correct — the preview says the path"; tour 9 |
| 2 / E2: Desfazer um botão + Refazer + linha do tempo | Versão vigente ciente de correção (`_ultima_decisao_efetiva`); desfazer de correção volta à anterior, senão Pendentes; `refazer` (só o próprio desfazer, até 10 min); `linha_do_tempo` com a desfeita marcada | `services/aplicador.py:296`, `:1446–1453`; `services/versoes.py:163,593,615` | `test_desfazer_um_botao_volta_versao_e_depois_pendentes`, `test_refazer_correcao`, `test_casar_desfazer_refazer_reabre_e_quita`; tour 9 |
| E2: motivo 4 toques + texto livre | Conta ou produto errado / Parceiro errado / Título errado / Lançado em dobro; texto livre obrigatório só em obra alheia, de outro dia, automática ou sem histórico (Gestor). Código livre (texto) continua aceito (MCP e U da sessão) | `services/versoes.py:58,68,93`; `aplicador.desfazer(..., texto=)`; `gzc.api.desfazer(..., texto=)` | `TestConc12Autoria.test_gestor_em_obra_alheia_precisa_de_texto`; hoot "Undo of someone else's work needs the free text" |
| 10 / E2: dia da filial | `contexto.hoje_unidade`/`agora_unidade` chamam `gz_base.hoje` (ver §4); recusa diz quem e quando | `services/contexto.py:72,85`; `services/versoes.py:85,93` | `test_dia_e_o_da_filial_nao_o_do_navegador` (no main: `[22] != []` — o operador desfazia no "dia seguinte" da filial), `test_operador_so_o_proprio_e_recusa_diz_quem` |

Prova do vermelho: cópia do `main` + os testes novos (`/home/claude/logs/conc12_vermelho_1215_100349.log`): **24 testes, 22 vermelhos** (7 falhas + 15 erros); os 2 verdes são os negativos (`produto_ambiguo`, `despesa_comum`). O teste da ponte não roda no `main` (a ponte importa `versoes`).

## 3. Testes (runner, gz_addons instalado — ver §6)

| Execução | Log | Resultado |
|---|---|---|
| Linha de base `main` | `/home/claude/logs/conc12_base_1215_082622.log` | 557 testes: 9 falhas + 1 erro (todos preexistentes) |
| Ramo (1ª) | `/home/claude/logs/conc12_depois_1215_095238.log` | 582: 12 + 1 → 3 meus corrigidos (chave `feita` no contrato do `detalhe`, contagem de tours 8→9, regex do nome do usuário) |
| Ramo, suíte completa | `/home/claude/logs/conc12_final_1215_100549.log` | 582: 10 + 1 — os 9+1 preexistentes e **1 meu**: `test_formato_identico_as_fixtures_e_json` pegou um defeito real (em `simulacao.py` a lista `falta` nova sobrescrevia o valor `falta` da diferença em `soma`); corrigido |
| Ramo após a correção (`gz_conciliacao`) | `/home/claude/logs/conc12_final2_1215_101659.log` | **548: só as 2 preexistentes do módulo** (`test_categorias_habituais_e_par`, `test_relatorio_do_mes`). As pontes (mcp, kit, financeiro_br, fechamento) já estavam só com as preexistentes na execução anterior; a correção não as toca. |

Falhas preexistentes iguais nos dois lados (não são desta frente): `test_api.TestApiFormato.test_categorias_habituais_e_par`, `test_saldo_metricas.TestSaldo.test_relatorio_do_mes`, `gz_conciliacao_mcp.TestContratoMcp.test_escritas_passam_pelo_gzc`, `.test_nenhuma_ferramenta_chama_o_motor_antigo`, `.test_formato_igual_ao_antigo` (5 subtestes), `TestIsolamentoMcp.test_fila_nao_mostra_outra_empresa` (erro).

Tours e hoot (rodam desde que o coordenador instalou o `websocket-client`; em inglês, `SEM_PT=1`):
- `/home/claude/logs/conc12_tela3_1215_104156.log` (antes): 3 falhas em 12 — tour 7 (preexistente no main), hoot "Done tab — Enter asks the one-tap reason" e tour 9. As duas últimas eram **defeitos reais da tela**, não do teste:
  1. os motivos de um toque são `<button>`; o Enter global ignora alvo `button` (`NATIVOS_ENTER`), então "toca o motivo e Enter" não confirmava. Correção: Enter num `.o_gzc_motivo_opcao` confirma (`conciliar_action.js`, `foraEnter`).
  2. depois de Gravar a correção (ou Desfazer/Cancelar) o botão focado some e o foco ia para o `body`, fora da área dos atalhos: o Enter seguinte não chegava à tela. Correção: `fecharFeita()` pede o foco de volta (`focoPedido++`, `conciliar_model.js`).
- `/home/claude/logs/conc12_tela4_1215_105027.log` (depois): **1 falha em 12, só o tour 7** (preexistente no main).
- Suíte do `gz_conciliacao` com pt_BR depois disso (`/home/claude/logs/conc12_final3_1215_105402.log`): 548 testes; fora as 2 preexistentes, só falham os tours, que agora rodam e esperam a tela em inglês (com pt_BR caem todos, 1 a 9, como no main); o hoot passa. Nada novo.

## 4. Decisões

- **Dia da filial sem dependência nova.** `gz_conciliacao` não obtinha o fuso da empresa em lugar nenhum (só `context_today`, fuso do usuário). A regra tem dono — `gz_base.hoje` (parceiro da empresa, senão America/Sao_Paulo). Em vez de copiar a regra ou acrescentar `gz_base` ao `depends` (o módulo é declarado independente: `account`, `mail`, `web`), `contexto.hoje_unidade` IMPORTA `gz_base.hoje` (Python puro; o `gz_base` é `auto_install` e está em toda base da suíte) e, só se o import falhar (instalação avulsa), volta ao comportamento antigo — sem regra duplicada. Catraca de data UTC do `gz_conciliacao`: 19 → 17.
- **Versões sem segundo histórico**: `gzc.decisao` ganhou `resultado='corrigida'`, `decisao_anterior_id` e `gravado_json` (snapshot do que cada versão deixou). Correção guarda `antes`/`depois` em `rateio_json`; desfazer de correção é uma `desfeita` com `decisao_desfeita_id` = a correção.
- **Corrigir não mexe em transferência** (não há linha de natureza) nem em valor/data/título casado (isso é Desfazer + casar).
- **Completar pelo Operador em qualquer linha** (só preenche o que está em branco, nunca sobrescreve) — por isso não passa pela regra de autoria do Corrigir.
- **Enter na Feitas** agora abre o motivo (antes desfazia direto com texto fixo); hoot ajustado de propósito.
- **Aprendizado na correção**: `desfez` (a versão anterior estava errada) + `aplicou` (a nova).
- Ponte de fechamento: o gancho `_gz_verificacoes` do `gz_fechamento` já existia; usado com `_gz_contribuir`. Item bloqueante só com a política ligada.

## 5. Fontes de verdade (regra → dono)

| Regra | Dono |
|---|---|
| Porta de gravação da tela e do MCP | `gzc.api` (`corrigir`, `corrigir_previa`, `desfazer`, `refazer`, `completar_lote`, `simular`, `detalhe`) |
| Qual é a versão vigente da linha | `aplicador._ultima_decisao_efetiva` (`versoes.versao_vigente` só chama) |
| Histórico/versões | `gzc.decisao` (nenhum outro registro) |
| Produto da conta / conta do produto | `contas.produto_da_conta` / `contas.conta_do_produto` |
| Produto×conta divergente → revisão | `aplicador.aviso_produto_conta` (Lançar e Corrigir) |
| O que é linha de natureza; fila Completar | `contas.linhas_natureza`, `contas.dominio_natureza_incompleta` |
| Caso comum preenchido (produto, banco) | `services/preencher.py`; parceiro do banco = `account.journal.gzc_parceiro_banco_id` |
| Caminho no lugar × desfaz+refaz | `versoes.caminho` |
| Quem pode corrigir/desfazer; motivos | `versoes.exigir_autoria`, `versoes.motivos`, `versoes.texto_motivo` |
| "Hoje"/hora da filial | `gz_base.hoje` (via `contexto.hoje_unidade`/`agora_unidade`) |
| Política "fechar só com Completar vazia" | `res.company.gzc_completar_para_fechar`; item do checklist `versoes.verificacao_fechamento`; checklist `gz.fechamento.mes._gz_verificacoes` (gz_fechamento) |
| Gravar linhas no lançamento do extrato (banco movido uma vez) | `aplicador._Aplicacao._gravar/_conciliar/_pos_condicao` (reusados pelo caminho desfaz+refaz) |

Duplicação nova: nenhuma (a constante `RESULTADOS_VERSAO` que eu tinha posto também no modelo foi removida; a checagem produto×conta foi extraída para um dono só).

## 6. Verificadores

- `gz_base/lint.py`: versão × CHANGELOG sem problema em `gz_conciliacao` e `gz_conciliacao_fechamento` (os 3 problemas de "sem CHANGELOG" das pontes antigas já existiam). Data UTC `gz_conciliacao` 17 (era 19).
- `verificar.py`: só os 4 falsos positivos conhecidos (`gz_portal_recepcao.acao` ×3, `gz_clinica.action_gz_abrir_origem`).
- `detectar_colisoes.py`: nenhuma colisão perigosa.
- `auditar_odoo.py`: em `gz_conciliacao/views` os mesmos 4 do `main`; o campo novo do diário já leva `base.group_system`.
- O `lint.py` deste ramo (base `main`) não tem o verificador de duplicação `--linha-de-base` (é do `obra0512a`): duplicação conferida à mão (§5).

## 7. Pendências

1. **Produção**: preencher "Banco (parceiro)" nos 5 diários Santander (ids 6, 118, 128, 123, 133) com o parceiro 2839 BANCO SANTANDER (BRASIL) S.A. — sem isso, tarifa/IOF/juros não ganham o banco sozinhos (vão para Completar). Decidir se `rendimento` também leva o banco (o Playbook 11 diz que sim; a proposta citou só tarifa/IOF/juros, e foi o que fiz).
2. **Instalação fresca do `main`** quebra ao instalar `gz_mcp` sem `gz_addons` (`gz_nfe_recebida_views.xml:337` usa `res.partner.gz_is_prestador_pj`, que é do `gz_addons`, sem dependência declarada). Rodei as duas pontas com `gz_addons` na lista. É defeito preexistente de outra frente.
3. Tour 7 (preexistente no main) segue falhando em inglês; os tours com pt_BR exigem a tela em inglês (convenção do runner `SEM_PT=1`).
4. Desfazer em LOTE (Gestor, barra da Feitas) ainda manda texto fixo — não pede os 4 motivos (fica para a entrega 4, com a tela do lote).
5. `gz_base/tests/catraca_b3.py` ainda diz `gz_conciliacao: 19`; baixar para 17 quando o `gz_base` for tocado (não mexi em módulo de outra frente).
6. Entregas 3 e 4 (MCP como adaptador do `gzc.api`, travar o desfazer nativo, "É de outra empresa") não fazem parte desta frente.
7. Pacote: `-u gz_conciliacao` (campos novos, sem migração) e a ponte `gz_conciliacao_fechamento` entra sozinha (`auto_install`) onde houver `gz_fechamento`; backup antes, como sempre.
