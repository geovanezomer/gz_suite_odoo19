# INTEG1: integração F3 + limpeza 1 + F3 etapa 3c, e o pacote convsul_obra1512b (15/12/2026)

Ramo `arq_integ1` (worktree `/home/claude/wt/arq_integ1`), enviado ao GitHub.

| Commit | O quê |
|---|---|
| `5200793` | merge de `arq_limpeza1` (cece261) sobre `arq_f3_motor` (d3457f8) |
| `74340ac` | F3 etapa 3c: decisões 6, 7 e 8 do dono (acréscimo do coordenador) |
| `732454a` | 3c: texto de ajuda nos dois campos novos da janela |

## 1. Base

`git merge-base --is-ancestor`: `main` (e9d7ae9, a produção de 15/12) e `obra0512a` (3d633d8) já
estão contidos em `arq_f3_motor`. A F2 (`arq_f2_fabrica`) também está. Não faltava nada.

## 2. Conflitos e como resolvi

Não houve conflito de código. Os 9 conflitos foram só de metadados, o problema X1 da revisão
independente: a F2 e a limpeza usaram o mesmo número.

| Arquivo | Resolução |
|---|---|
| `__manifest__.py` de gz_clinica, gz_clinica_adesao, gz_contratos_clinica, gz_portal_recepcao | uma versão nova, maior que as duas origens (ver §4) |
| `CHANGELOG.md` dos mesmos 4 | ficaram as entradas da F3. O bloco da limpeza, numerado com o mesmo número da F2 (85.13.1, 5.50.2, 2.34.1, 6.41.1), entrou **uma vez** na entrada nova de integração, e a nota diz isso. Nenhum título de versão ficou duplicado. |
| `gz_clinica/tests/__init__.py` | importa os testes das duas obras (`test_f3_*` e `test_limpeza_log_0612`) |

Conferências semânticas depois do merge:
- Procurei os 21 nomes removidos pela limpeza, por nome (palavra inteira), na árvore integrada, F3 incluída: nenhum chamador.
- Os 14 públicos "só log" também não têm chamador novo na F3.
- Busquei os 21 nomes no **banco de produção** pelo MCP (`ir.actions.server.code`, que cobre os crons, `ir.ui.view.arch_db` e `mail.template.body_html`): 0 registros. Isso fecha o L1-4 da revisão.
- Todo `tests/test_*.py` dos diretórios alterados desde `main` está importado no `__init__`.
- O L1-1 da revisão (o subteste do `gz_conta_do_tipo_contrato` sem argumento) é falso alarme. O teste passa `self.env["hr.employee"]` por uma expressão condicional (`test_limpeza_log_0612.py`, linha do `alvo(...)`).
- Nenhum módulo e nenhum método público foi apagado por mim.

## 3. F3 etapa 3c: decisões 6, 7 e 8 do dono

| Decisão | Correção | Teste (vermelho no d3457f8) |
|---|---|---|
| **6.** A multa do termo de saída é a da data do pedido | O termo guarda o momento do pedido: `gz.contrato.gz_motor_pedido_em`, gravado pelo motor na geração (`motor_termo._gz_motor_termo_gerado`). Termo antigo usa `create_date`. `_gz_motor_dados_do_termo("excluir")` leva `pedido_em`. O dono da multa, `gz.clinica.familia._gz_multa_da_saida`, converte o momento ao dia da unidade por `_gz_dia_do_pedido_da_saida` (`vinculo_contrato.py`). Assim a prévia do efeito, o termo impresso e a cobrança dão o mesmo valor. A cobrança no `write` usa a marca do servidor `MARCA_DIA_DO_PEDIDO` + `gz_multa_dia`, lida em `_gz_multas_proprias_da_saida`. O canal nunca escolhe o dia: o `pedido_em` sai dos dados do canal, e o `gz_multa_dia` mandado pelo cliente não vale. | `test_dec6_assinado_dias_depois_cobra_a_multa_do_pedido`, `test_dec6_a_saida_cobra_a_multa_do_dia_do_pedido`, `test_dec6_o_dia_do_pedido_e_o_da_unidade`; e a guarda `test_dec6_o_dia_mandado_pelo_cliente_nao_vale` |
| **7.** "Isentar a multa" do gestor no backend | Na janela "Tirar do contrato" (`gz.clinica.vinculo.confirmar.wizard`) entram `isentar_multa` e `isentar_motivo` (obrigatório). O campo `gz_pode_isentar_multa` vem de `familia._gz_pode_isentar_multa(Ator.interno)`. A janela só repassa `isentar` ao `excluir` do motor. Quem pode isentar e a exigência do motivo continuam no motor (`so_gestor`, `isencao_sem_motivo`). A isenção vai ao termo (`gz_motor_isencao`). O grupo da isenção fica fora do bloco que o erro esconde. Nenhum papel novo no portal. | `test_dec7_o_gestor_isenta_a_multa_na_janela_do_backend`, `test_dec7_sem_motivo_o_motor_recusa`, `test_dec7_a_recepcao_nao_isenta` |
| **8.** NFS-e no desfazer | O dono da nota (`gz_emissao_notas_focus`) ganhou `account.move._gz_pedir_cancelamento_nfse(motivo)`. Para nota autorizada ou em emissão, ele cria uma atividade "Cancelar a NFS-e: <fatura>" para o responsável da fatura (o mesmo destinatário do `_gz_avisar_erro_fiscal`), uma por fatura e sem cancelar nada. O `gz_clinica` chama esse método em `_gz_desfazer_multa_da_saida` depois do estorno contábil, por checagem opcional (`hasattr`), sem dependência. | `test_dec8_desfazer_com_nfse_emitida_abre_a_tarefa_do_financeiro`; `gz_emissao_notas_focus/tests/test_pedir_cancelamento_nfse.py` (3 testes) |

Testes: `gz_clinica/tests/test_f3_c3c.py`, `gz_contratos_clinica/tests/test_f3_c3c_termos.py` e
`gz_emissao_notas_focus/tests/test_pedir_cancelamento_nfse.py`, todos com a tag `gz_f3_c3c`. O
`test_f3_c3_termos.py` ganhou uma base sem testes, `_BaseC3Termos`, com o mesmo cenário; os testes
antigos não mudaram.

- **Vermelho:** rodei em `/home/claude/wt/c3c_prova_d34` (d3457f8 + só os testes), log `c3c_verm2_d34_1215_203416.log`. Deu 11 testes: 2 falhas + 10 erros (com subtestes). O único verde é a guarda `o_dia_mandado_pelo_cliente_nao_vale`, que já passava porque o código antigo ignorava o contexto.
- **Verde:** log `c3c_alvo2_1215_203416.log`, com as tags `gz_f3_c3c,gz_f3_c3,gz_limpeza_log,gz_f3_e3,gz_f3_e5`: **49 testes, 0 falha**. Depois da ajuda, `c3c_final_1215_223727.log`: `gz_f3_c3c` + `gz_f3_c3` verdes.

Achado no caminho: o `_gz_desfazer_multa_da_saida` estorna por `_reverse_moves` direto. O
`gz_emissao_notas_focus` tem `_gz_estornar_via_wizard` como "fonte única" do estorno, mas o núcleo não
pode depender dele. Ficou como está (é o REAUD-3). Vai ao plano de consolidação: P2, dono proposto
`gz_emissao_notas_focus`, com ponte.

## 4. Versões (uma vez, maiores que as duas origens e que a produção)

| Módulo | Produção | F3 | Limpeza 1 | **Integração** |
|---|---|---|---|---|
| gz_clinica | 85.8.0 | 85.18.0 | 85.13.1 | 85.18.1 → **85.19.0** (3c) |
| gz_clinica_adesao | 5.47.0 | 5.51.0 | 5.50.2 | **5.51.1** |
| gz_contratos_clinica | 2.30.0 | 2.39.0 | 2.34.1 | 2.39.1 → **2.40.0** (3c) |
| gz_portal_recepcao | 6.35.0 | 6.44.0 | 6.41.1 | **6.44.1** |
| gz_emissao_notas_focus | 18.11.0 | — | 18.11.1 | **18.12.0** (3c) |

Os módulos tocados só por uma das obras mantêm a versão dela, que já é única e maior que a da
produção: gz_base 2.8.0, gz_contratos 1.13.1, gz_clinica_caixa 1.6.2, gz_clinica_repasse_rh 1.2.0,
gz_rh_clts_pjs 36.14.1, gz_addons 22.4.1, gz_automation 4.16.1, gz_financeiro_br 43.1.1,
gz_mcp 54.4.1, gz_sign 6.25.1, gz_tracking 1.3.1, whatsapp_mkt 7.16.1 e gz_conciliacao 1.0.18 (este
fora do pacote, ver §7). Cada entrada tem CHANGELOG.

## 5. Suíte × linha de base

A rodada única dos 17 módulos (`integ1_suite2`) morreu quando o contêiner reiniciou. Repeti em duas
metades, sobre `74340ac`.

| Rodada | Resultado | Comparação |
|---|---|---|
| A: os 8 do pedido (`integ1_suiteA_1215_212348.log`) | **4130 testes, 8 falhas + 9 erros** | as 17 estão todas em `linha_de_base_0512a_falhas.txt`; **nenhuma nova**. O C3 (4120) tinha 20, e as 3 de fora eram do balcão, corrigidas em d3457f8. |
| B: os 9 que a limpeza tocou fora da lista (gz_addons, gz_automation, gz_conciliacao, gz_emissao_notas_focus, gz_financeiro_br, gz_mcp, gz_sign, gz_tracking, whatsapp_mkt) (`integ1_suiteB_1215_212348.log`) | **2759 testes, 30 falhas + 22 erros** | contra a base da própria limpeza (`l1_antes_B` + `l1_depois_B2`, mesmo conjunto): as únicas novas são os **8 tours da conciliação** (`gzc_tours`); 7 da base passaram |
| Tours do balcão, SEM_PT=1, tags dos `test_*_tours.py` (`integ1_tours2_1215_203931.log`) | **475 testes, 0 falha** | igual ao C3 |

**Os 8 tours da conciliação são do ambiente, não da integração.** Prova:
- Na produção (`main_ref`, e9d7ae9), com pt_BR (`gzc_tours_main_1215_214047.log`), os 8 falham igual: o tour procura o texto "Ready" e a tela está em português.
- Com SEM_PT=1, no integ (`gzc_tours_integ_sempt`) e na produção (`gzc_tours_main_sempt`), sobra o mesmo `test_tour_7_confira_com_troca_de_conta` (a categoria "Bank fees"), nos dois.
- A integração não muda a conciliação além da remoção da `da_raiz` sem uso.

Na rodada combinada interrompida apareceram 3 falhas do `gz_addons` `TestPadraoAuditoria2209`
(cobertura de ajuda do gz_clinica, gestor como porteiro, rota pública). Elas só aparecem quando o
gz_clinica está instalado junto. Falham iguais na produção (`padrao_main2`, cobertura 90%) e na
F3 (`padrao_d34b`, 89%): são preexistentes e ficam fora da linha de base 0512a, que não roda esse
teste com o gz_clinica. Os campos novos da 3c ganharam ajuda (`732454a`). Abri como pendência no §9.

## 6. Verificadores (HEAD 732454a)

- `gz_base/lint.py --linha-de-base`: **duplicação nova 0** (429 grupos, igual à F3).
- `lint.py` versão × CHANGELOG: os mesmos 15 problemas, todos em módulos não tocados.
- `verificar.py`: só os 4 falsos positivos conhecidos (`gz_portal_recepcao.acao` ×3, `gz_clinica.action_gz_abrir_origem`).
- `detectar_colisoes.py`: nenhuma colisão perigosa.
- `auditar_odoo.py --ordem --related --acl --views`: os mesmos 4 achados (gz_conciliacao).

## 7. Pacote

`/home/claude/pacotes/convsul_obra1512b.tar.gz`
- SHA-256 `38f8fdd1e4fc51015864630538f2c61b87d1f532e6def58aa341861019e0756c`, 32 MB, 2405 entradas.
- Gerado por `git archive` do commit `732454a`: sem `__pycache__`.
- 17 pastas na raiz: gz_addons, gz_automation, gz_base, gz_clinica, gz_clinica_adesao, gz_clinica_caixa, gz_clinica_repasse_rh, gz_contratos, gz_contratos_clinica, gz_emissao_notas_focus, gz_financeiro_br, gz_mcp, gz_portal_recepcao, gz_rh_clts_pjs, gz_sign, gz_tracking, whatsapp_mkt.
- Conferido por dentro: `tar -tzf` e as versões dos 17 manifestos extraídos batem com o §4.

**Fora de propósito: `gz_conciliacao`.** Ele mudou em relação a `main` (a limpeza tirou a `da_raiz`,
versão 1.0.18). O pacote `convsul_conc1512a` leva o `gz_conciliacao` 1.2.1; se o 1.0.18 fosse
extraído depois dele, a conciliação **voltaria para trás**. A remoção fica no ramo e entra na
integração com `arq_conc12`. Hoje o `arq_conc12` ainda tem a `da_raiz` (sem uso).

Teste de atualização (`upg_obra1512b_1215_224258.2.log`):
- Primeiro, instalação dos 17 com o código de produção.
- Depois, `-u` com a pasta de produção e o pacote extraído por cima, como no VPS.
- Resultado: rc=0, **0 ERROR/CRITICAL**, as versões novas gravadas e a rotina `cron_gz_idade_dependentes` removida pela migração 85.9.0.

Instruções: `/home/claude/pacotes/convsul_obra1512b_INSTALAR.md`, no modelo do conc1512a:
- hash;
- backup do banco e da pasta de addons, com a conferência de tamanho;
- conferência das versões depois de extrair;
- um `-u` só, na ordem das dependências;
- Docker local primeiro, com `$env:GZ_DB_PW`; depois o VPS por `ssh convsul` (convsul_odoo/convsul_db, `/opt/convsul/addons`, `--no-http`), nunca `--test-enable`, nunca `docker restart` no meio do `-u`, nunca `rm -rf`;
- retenção;
- a lista "O que muda para quem opera".

## 8. Fontes de verdade

| Regra | Dono |
|---|---|
| Multa de quem sai (prévia, termo, efeito) | `gz.clinica.familia._gz_multa_da_saida` → `_gz_multa_propria_na_saida` |
| O dia da multa do termo de saída (decisão 6) | `gz.clinica.paciente.convenio._gz_dia_do_pedido_da_saida` (o momento: `gz.contrato.gz_motor_pedido_em`, gravado em `_gz_motor_termo_gerado`) |
| A multa cobrada na gravação da saída | `_gz_multas_proprias_da_saida` (lê o dia só com `MARCA_DIA_DO_PEDIDO`) |
| Quem isenta a multa (balcão, backend, termo) | `gz.clinica.familia._gz_pode_isentar_multa`; a janela do backend só repassa `isentar` |
| A isenção gravada no termo | `motor_termo._gz_motor_termo_gerado` (`gz_motor_isencao`) |
| Pedir o cancelamento da NFS-e de um lançamento estornado | `gz_emissao_notas_focus`: `account.move._gz_pedir_cancelamento_nfse` |
| Estorno da multa da saída desfeita | `vinculo_excecoes._gz_desfazer_multa_da_saida`. Duplicação conhecida com `_gz_estornar_via_wizard` (§3): P2, dono proposto `gz_emissao_notas_focus` |
| Diário "Diversos" do lançamento do extrato | `gz_mcp/models/mcp_lancamento.py`. O relatório da limpeza citava `mcp_extrato_lancar` (L1-2). |

Nenhuma duplicação nova (lint).

## 9. Pendências

1. O conc1512a e este pacote são independentes. A remoção da `da_raiz` no `gz_conciliacao` espera a integração com `arq_conc12`.
2. `TestPadraoAuditoria2209` (gz_addons) falha na produção com o gz_clinica instalado: cobertura de ajuda em 89–90%, 2 porteiros `group_gestor` sem justificativa, 1 rota pública sem justificativa. É preexistente; a decisão é do dono. Também não roda na linha de base 0512a.
3. `gzc_tours`: precisam de SEM_PT=1, e o tour 7 ("Bank fees") falha na produção também.
4. Janela de 30 dias dos 14 públicos da limpeza: conferir o log do VPS depois da instalação.
5. Ficam abertos os itens 2 (herança S2e com a exclusão assinada depois da aprovação) e 3 (troca desfeita sem produto) do relatório C3. A decisão 6 fecha o item 1; a decisão 7 fecha o item 4 no backend; a decisão 8 fecha o item 5.
6. Worktree de prova `/home/claude/wt/c3c_prova_d34`: pode sair.
