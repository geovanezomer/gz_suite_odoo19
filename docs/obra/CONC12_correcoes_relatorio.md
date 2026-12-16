# CONC12 — correções da revisão independente (rodada 1) + decisões do dono (15/12)

Ramo `arq_conc12`, de `a4943c4` para **`15dd371`** (código e testes) + **`c023d75`** (CHANGELOG), já no GitHub.
Versões: `gz_conciliacao` 19.0.1.1.0 → **19.0.1.2.0** (migração `19.0.1.2.0`), `gz_conciliacao_fechamento`
19.0.1.0.0 → **19.0.1.1.0**, `gz_conciliacao_mcp` 19.0.1.0.3 → **19.0.1.0.4** (ganhou o `CHANGELOG.md`). `gz_mcp` não foi tocado.

## 1. Achados da revisão

Prova do vermelho: cópia de `a4943c4` com os testes novos (`/home/claude/logs/c12r_vermelho2_1215_114413.log`):
**14 de 14 vermelhos** (11 falhas + 3 erros), cada um pelo motivo certo (a mensagem está no log).

| Achado | Situação | Onde (arquivo:linha) | Teste (vermelho em a4943c4 → verde) |
|---|---|---|---|
| SEG-1 P1 | **FECHADO** (decisão do dono 1) | `services/versoes.py:163` `e_completar`, `:169` `versao_autora`; usado em `previa`, `corrigir` e `_gravar_versao` (caminho); `api/gzc_api.py:555` (`pode_corrigir`/`exige_texto` pela autora; `exige_texto_desfazer` pela vigente) | `test_seg1_completar_nao_torna_o_operador_autor` (antes: "AccessError not raised"), `test_seg1_completar_legado_continua_pelo_ciclo` (antes: `'no_lugar' != 'ciclo'`) |
| BUG-2 P2 | **FECHADO** | `services/versoes.py:319` `PROTEGIDOS` + `:323` `_comandos`: com produto regrava `tax_ids` atual (Odoo 19 `_compute_tax_ids` devolve vazio em `entry`) | `test_bug2_completar_preserva_impostos` (antes: `account.tax() != account.tax(6,)`) |
| BUG-3 P2 | **FECHADO** | `services/versoes.py:236` `NadaMudou`; `:622` `_nao_restaura`; `:643` `voltar_versao` só registra sem gravar quando é `NadaMudou`; os outros erros viram recusa "Não dá para voltar à versão anterior: …" | `test_bug3_desfazer_sem_versao_gravavel_recusa` (antes: `[2] != []`) |
| BUG-4 P2 | **FECHADO** (decisão do dono 3) | dono: `services/aplicador.py:1495` `_versao_raiz`, `:1504` `_desfazer_linha(total=)`, `desfazer(total=)`; `api/gzc_api.py:1075`; adaptador `gz_conciliacao_mcp/models/ai_tool_conciliacao.py:541` (`total=True`, só isso) | `test_bug4_desfazer_total_de_linha_corrigida_volta_a_pendentes` (antes: TypeError `total`) — fatura volta a `not_paid` e a linha a Pendentes. Na ferramenta MCP com token não há teste próprio: a suíte do `gz_conciliacao_mcp` já falha antes (ver §3) |
| BUG-5 (a) P2 | **FECHADO** | `models/account_move.py` (novo, `@api.ondelete`) → `models/account_bank_statement_line.py:112` `_gzc_exigir_sem_decisao` (dono único da regra) | `test_bug5_apagar_lancamento_com_decisao_recusado` (antes: "UserError not raised") |
| BUG-5 (b) / trava da importação | **FECHADO** (decisão do dono 2) | `services/importador.py:822` (token de contexto), `:869` (Operador recusado, sem mandar ao administrador); exceção na trava `account_bank_statement_line.py:112`; cópia da linha `models/gzc_decisao.py:87` + `create` `:128`; migração `migrations/19.0.1.2.0/post-migrate.py` | `test_importador.test_gestor_desfaz_importacao_com_linha_conciliada_e_desfeita` (antes: o gestor também era recusado) |
| ENG-6 P2 | **FECHADO** | `services/contas.py:91` `contas_de_passagem`, `:98` `conta_de_natureza` (o dono), `:104` `linhas_natureza`, `:122` domínio da fila; `services/simulacao.py:115` `_specs_casadas` + `:211` (a prévia chama o dono e exclui a linha que vai ser casada); `aplicador.exigir_chave` (`:420`); `gzc.api._gzc_sumidas` (`gzc_api.py:197`); `_normalizar` chama `aplicador.validar_*` | `test_eng6_previa_e_fila_mesma_regra` (antes: a prévia marcava `natureza: True, falta: [produto, parceiro]` numa linha casada). Verificador de duplicação: os 3 grupos do `gz_conciliacao` sumiram (ver §4) |
| BUG-7 P3 | **FECHADO** | `services/versoes.py:629` `_parceiro_liquidez_antes` (restaura `parceiro_liquidez_antes`; Completar passa a gravá-lo e, se for antigo, a perna do banco fica como está) | `test_bug7_desfazer_completar_mantem_parceiro_do_banco` (antes: `res.partner() != res.partner(16,)`) |
| SEG-8 P3 | **FECHADO** | `services/aplicador.py:432` `validar_conta`, `:458` `validar_parceiro`, `:474` `validar_produto`, `:486` `validar_analitica`, chamados por Lançar (`_planejar_lancar`), Corrigir e Completar (`versoes._normalizar`). Só o valor que MUDA é validado | `test_seg8_parceiro_de_outra_empresa_recusado` (antes, o Completar caía num erro genérico de "inconsistência de empresa" do `gzc.padrao`, depois de gravar) |
| BUG-9 P3 | **FECHADO** | mesmo `PROTEGIDOS`: com conta, parceiro ou produto, regrava a analítica atual | `test_bug9_corrigir_parceiro_nao_puxa_analitica_do_modelo` (antes: `{'1': 100.0}`) |
| ENG-10 P3 | **FECHADO** (decisão do dono 4) | fail-closed: `gz_conciliacao_fechamento/models/gz_fechamento_mes.py:30` → `services/versoes.py:843` `verificacao_fechamento_falhou`; dispensa: `versoes.py:805` `dispensar`, `gzc_api.py:1148` `dispensar_completar`, campo `account.bank.statement.line.gzc_completar_dispensa`, `resultado='dispensada'`, domínio `contas.py:134`, limpeza no desfazer `aplicador.py:1557`; botão em `painel_feita.xml/js` | `test_falha_na_checagem_bloqueia_com_a_politica` (antes: StopIteration, o item sumia), `test_dispensar_completar_com_motivo` (antes: o método não existia); hoot: "a Manager dismisses…", "an Operator has no dismiss button" |
| BUG-12 P3 | **FECHADO** | `services/versoes.py:505`: aprendizado só quando muda conta, produto ou parceiro | sem teste próprio (o efeito está nos eventos de `gzc.padrao`). Fica para a rodada 2 se o revisor exigir |
| ENG-11 P3 | NÃO FECHADO | `services/contexto.py` importa `gz_base.hoje` sem `depends` | Mexe na arquitetura (ponte ou `depends`) e não é causa simples. Funciona onde o `gz_base` está no caminho de addons (toda base da suíte) |
| UX-13 P3 | **FECHADO** (decisão do dono 2) | texto da trava `account_bank_statement_line.py`: não manda mais "pedir ao administrador", aponta a saída real (o Gestor desfaz a importação) | coberto por `test_apagar_linha_com_decisao_recusado` (regex) e pelo teste da importação (`assertNotIn('administrator')`) |
| ENG-14 P4 | **FECHADO** | faltavam testes de SEG-1, BUG-2 a BUG-5: agora todos têm teste, e todos falham em a4943c4 | — |
| ENG-15 P4 | NÃO FECHADO | `_gzc_completar_ids` refaz a busca histórica a cada carga da fila | É desempenho, sem defeito, e hoje o volume é pequeno. Pede uma medição antes de mudar |

**Decisão do dono (15/12 11:15), rendimento:** `services/preencher.py:24` `REGRAS_ENCARGO` ganhou `'rendimento'`
(mesmo dono e mesmo caminho de tarifa, IOF e juros). Teste: `test_rendimento_leva_o_banco` (antes: `res.partner()`).

## 2. Decisões do dono — 15/12

1. **SEG-1: Completar não torna o operador autor.** A autoria e o caminho do Corrigir olham `versao_autora`, que volta por cima das versões de Completar. Lançamento legado completado continua indo pelo ciclo, só com o Gestor e com texto livre. Para desfazer, conta a versão vigente: quem completou hoje pode desfazer o próprio Completar, que só devolve os brancos.
2. **Importação errada.** O Gestor desfaz a importação que tem linha conciliada e depois desfeita. O Operador é recusado com "Só o Gestor da conciliação pode desfazer esta importação", sem mandar ao administrador. Linha ainda conciliada continua recusada para todos. Cada decisão guarda cópia da linha (`linha_data`, `linha_historico`, `valor`), preenchida no `create`; a migração preenche as decisões antigas. A exceção da trava só vale com um token de contexto que é um objeto Python, e nenhuma chamada RPC consegue forjá-lo.
3. **MCP `desconciliar_linhas`: desfazer total.** A regra mora no dono, `aplicador.desfazer(total=True)`. A decisão `desfeita` aponta para a versão raiz (a aplicação original), e por isso `_ultima_decisao_efetiva` dá vazio e a linha volta a Pendentes junto com o casamento. A autoria é conferida na vigente e na raiz. O adaptador do `gz_conciliacao_mcp` só passa `total=True`. O `gz_mcp` não foi tocado.
4. **Trava do fechamento fail-closed + dispensar.** Na ponte, uma falha da checagem vira o item "não foi possível conferir" (`quantidade=1`), que bloqueia quando a política está ligada e só informa quando está desligada; a falha vai para o log. A dispensa é só do Gestor e exige motivo. Ela grava a decisão `dispensada` na trilha (não conta como versão) e uma nota no chatter, e tira a linha da fila e da contagem da trava. Desfazer a conciliação limpa a dispensa.

## 3. Testes (runner)

| Execução | Log | Resultado |
|---|---|---|
| Antes (`a4943c4`, `gz_conciliacao`+`_fechamento`, pt_BR) | `/home/claude/logs/c12r_antes_1215_112015.log` | **549 testes: 11 falhas** = 2 que já existiam (`test_categorias_habituais_e_par`, `test_relatorio_do_mes`) + 9 tours (com pt_BR caem todos, como no main) |
| Vermelho (testes novos sobre `a4943c4`) | `/home/claude/logs/c12r_vermelho2_1215_114413.log` | **14/14 vermelhos** |
| Depois (`gz_conciliacao`, `_fechamento`, `gz_addons`, `gz_conciliacao_mcp`; pt_BR) | `/home/claude/logs/c12r_final2_1215_114745.log` | **571 testes: 19 falhas + 1 erro**. Todas já existiam: as 2 do módulo, as 9 de tour (pt_BR), as do MCP (`test_escritas_passam_pelo_gzc`, `test_nenhuma_ferramenta_chama_o_motor_antigo`, erro `test_fila_nao_mostra_outra_empresa`) e o hoot, que caiu por um defeito meu (o mock sem `exige_texto_desfazer`), corrigido com recuo para `exige_texto`; ver a linha abaixo |
| Tela em inglês (`SEM_PT=1`: hoot + tours) | `/home/claude/logs/c12r_tela_1215_120440.log` | **13 testes: 1 falha, só o tour 7**, que já falhava no main. O hoot passa, com os 2 testes novos do botão Dispensar |

Os testes novos ficam fora da lista de falhas: os 14 em Python e os 2 do hoot passam.
Observação: o `gz_conciliacao_mcp` só instala com `gz_addons` junto (sem ele, o `gz_mcp` falha na view `gz_nfe_recebida`, `/home/claude/logs/c12r_final_1215_114556.log`).

## 4. Verificadores

- `lint.py --linha-de-base` (verificador do `arq_verificador`): **duplicação nova 5 → 0 no `gz_conciliacao`**. Os grupos [4] "This bank line no longer exists.", [7] "This request has no key…" e [8] "The selected partner…" sumiram. Os 5 grupos que restam são de `gz_clinica`/`gz_portal_recepcao`. Esses arquivos não mudaram neste ramo (`git diff e9d7ae9..HEAD` vazio neles): vêm da diferença entre produção e a linha de base do `obra0512a`.
- `lint.py`: versão × CHANGELOG sem problema nos 3 módulos tocados. O `gz_conciliacao_mcp` agora tem CHANGELOG.
- `verificar.py`: só os 4 falsos positivos conhecidos (`gz_portal_recepcao.acao` ×3, `gz_clinica.action_gz_abrir_origem`).
- `detectar_colisoes.py`: nenhuma colisão perigosa.
- `auditar_odoo.py --ordem --related --acl --views`: no `gz_conciliacao/views`, os mesmos 4 de antes (nenhuma view foi tocada).
- i18n: `.pot` e `pt_BR.po` atualizados à mão. O teste `test_i18n` passa no `final2`: a primeira tentativa acusou só "Journal Entry", que é a descrição do `account.move` herdado, e foi incluída.

## 5. Fontes de verdade

| Regra | Dono |
|---|---|
| O que é linha de natureza | `services/contas.py` `conta_de_natureza` + `contas_de_passagem`, usados por `linhas_natureza`, `dominio_natureza_incompleta` e `simulacao.simular` |
| Conta, parceiro, produto e analítica permitidos numa contrapartida (empresa, arquivada, liquidez) | `services/aplicador.py` `validar_conta`, `validar_parceiro`, `validar_produto`, `validar_analitica`, usados por Lançar, Corrigir e Completar |
| Chave de idempotência obrigatória | `aplicador.exigir_chave` (`gzc.api._gzc_chave` e `versoes.corrigir` chamam) |
| Linha que sumiu num lote | `gzc.api._gzc_sumidas` |
| Campos que o Odoo recalcula e a correção preserva | `versoes.PROTEGIDOS` (em `_comandos`) |
| Quem é o autor da linha / caminho no lugar × ciclo | `versoes.versao_autora` + `propria_do_dia`/`exigir_autoria`/`caminho` |
| Versão vigente | `aplicador._ultima_decisao_efetiva`; raiz da cadeia: `aplicador._versao_raiz` |
| Desfazer (por versão ou total) | `aplicador.desfazer(total=)`; o MCP só passa o parâmetro |
| Parceiro do banco (tarifa, IOF, juros, rendimento) | `services/preencher.py` `REGRAS_ENCARGO`/`contas_encargo`/`parceiro` |
| Linha ou lançamento com decisão não se apaga; exceção da importação | `account.bank.statement.line._gzc_exigir_sem_decisao` (o `account.move` chama), com token de `importador.desfazer` |
| Cópia da linha na trilha | `gzc.decisao.create` (+ migração 19.0.1.2.0) |
| Item do fechamento (normal e falha) | `versoes.verificacao_fechamento` / `verificacao_fechamento_falhou` (título único `_titulo_fechamento`); a ponte só encaixa |
| Dispensa da fila Completar | `versoes.dispensar` (`gzc.api.dispensar_completar`), campo `gzc_completar_dispensa` |

## 6. Pendências

- ENG-11 (`gz_base` importado sem `depends`) e ENG-15 (desempenho da fila Completar): ver §1.
- BUG-12 sem teste próprio.
- Não há teste da ferramenta MCP `desconciliar_linhas` com token, porque a suíte do `gz_conciliacao_mcp` já falha antes. A regra está testada no dono.
- Erro na mensagem do commit `15dd371`: diz "22 testes novos", mas são 14 em Python e 2 no hoot. O CHANGELOG foi corrigido no `c023d75`; reescrever a mensagem pediria push forçado, e não fiz.
- Produção: a migração preenche `linha_data`/`linha_historico` das decisões antigas pela linha do extrato. As decisões que já estão órfãs (sem linha) ficam sem cópia, porque não há de onde copiar.
