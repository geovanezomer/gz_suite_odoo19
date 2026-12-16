# Obra ARQ · F3 etapa 3 — balcão pelo motor (E5) e C2 (revisão) — relatório

Ramo `arq_f3_motor` (worktree `/home/claude/wt/arq_f3_motor`), a partir de `0a16b03`.
Pedido: `/home/claude/obra/F3_etapa3_pedido.md`; revisão: `/home/claude/obra/REVISAO_F3.md`.

**Até onde foi: C (E5) e C2 (revisão + Q-A/Q-B/Q-C) inteiras, com commit e push. D (site, MCP)
não começou** (a C2 entrou antes da D por ordem do coordenador).

| Commit | Etapa | Versões |
|---|---|---|
| `1199cce` | C · E5 | gz_clinica 19.0.85.16.0 · gz_contratos_clinica 19.0.2.37.0 · gz_clinica_adesao 19.0.5.51.0 · gz_portal_recepcao 19.0.6.42.0 |
| `a6251ce` | C2 · revisão | gz_clinica 19.0.85.17.0 · gz_contratos_clinica 19.0.2.38.0 · gz_portal_recepcao 19.0.6.43.0 |
| `d64637c` | C2 · correção da suíte | gz_portal_recepcao 19.0.6.43.1 (o `sudo` da herança S2e saiu do `action_aprovar` público) |

Sem migração: os campos novos (`gz.contrato.gz_motor_troca`, `gz_motor_isencao`; a opção
`cancelar` de `gz_motor_acao`) nascem vazios.

---

## 1. Etapa C — E5: o balcão só coleta e chama o motor

| Item | Onde (arquivo:linha) | Teste |
|---|---|---|
| Ator e papel do balcão: `Ator.balcao` com o papel "recepcao" só se o usuário for da Gestão de Contratos (lido do banco) | `gz_portal_recepcao/models/motor_balcao.py:67`; `_gz_ator_motor`/`_gz_motor` `:41`, `:51` | `test_o_papel_do_balcao_e_conferido_no_banco` |
| Sair do convênio e Virar titular: a janela é a prévia do motor (frases, recusa, versão); a confirmação é `efetivar` (versão que a tela mostrou, chave do código de ato); o termo da FR14 nasce no gancho `_gz_motor_gerar_termo` com `gz_motor_acao`. O balcão só coleta o "conferi" e o CPF de quem assina (Q65) | `porta_unica.py:426` (`_gz_janela_saida_por_si`), `:526` (`_gz_termo_do_dependente`); `motor_balcao.py:81`, `:91`; frases no núcleo `familia_frases.frases_saida_por_si`; hidden `versao` em `views/porta_unica.xml` | `test_sair_pelo_proprio_pelo_motor_e_o_termo_aberto_no_motor`, `test_versao_da_tela_que_mudou_recusa` |
| Recusa `termo_aberto` no MOTOR (era da janela do balcão e do FR14): despacho `_gz_motor_termo_aberto`, respondido pelo balcão com `_gz_saidas_abertas_da_familia` (que já existia) | `familia_motor.py:397`, `:594` (excluir), sair/virar; `motor_balcao.py:74` | idem |
| Tirar dependente (FR14): `excluir` pelo motor, VÁRIOS no mesmo termo (`dados["junto"]`) | `saida.py:925` (`_gz_excluir_pelo_motor`); `familia_motor.py:402` (`_motor_junto`), `:594` | `test_tirar_dois_num_termo_pelo_motor` |
| Mudar de titular: janela = prévia do motor (com versão); confirmação = `efetivar` (a trava do motor nas duas famílias; saiu o `_gz_travar_vinculo` do balcão) | `porta_unica.py:590`, `:617` | `test_o4a_porta.test_mudar_de_titular_…` (ajustado: devolve a versão) |
| Editar contrato pelo motor: ação nova `alterar` (regra da alteração do núcleo; versão = `_gz_alteracao_versao`, a `versao_familia` que a confirmação já levava); o pedido nasce no gancho (`_gz_montar`) | `familia_motor.py:112`, `:868`; `editar.py:805`; `motor_balcao.py:115` | suíte do Editar (fr4, fr15, o3, o3t3a) verde |
| R1: o `incluir` do motor (backend, MCP) gera o PEDIDO do balcão — o mesmo do Editar | `motor_balcao.py:115`; `familia_motor.py:858` (`_motor_do_gerado`: `pedido_id`) | `test_r1_incluir_pelo_motor_gera_o_pedido_do_balcao` |
| S2d/S2e: sai um e entra outro no mesmo pedido → o termo de exclusão marcado `gz_motor_troca`; na assinatura, a saída sem a multa própria (`gz_troca_no_termo`); na aprovação, quem entra herda a permanência | `editar.py:968`, `:1192`; `motor_termo.py:57`, `:102`; `familia_motor.py` excluir efeito; `vinculo_contrato.py:823` | `test_s2d_o_editar_com_saida_e_entrada_marca_a_troca`, `test_s2d_a_previa_da_troca_nao_cobra_e_s2e_quem_entra_herda` |
| R2: mudar de titular encerra o termo de saída aberto DA PESSOA, pelo gancho de sempre com o filtro novo `vinculos` (nos 4 módulos que o implementam) | `vinculo_mudar_titular.py:270`; `vinculo_cancelamento_familia.py`, `termos.py`, `conferencia.py`, `saida.py:619`, `motor_termo.py` | `test_r2_mudar_de_titular_encerra_o_termo_de_saida_aberto`; `test_f3_e3_ponte…mudou_de_familia` (ajustado) |
| R3: o termo de cancelamento assinado cancela pelo motor (`cancelar` com `Ator.termo`); os dados do termo (data do pedido, isenção conferida) por `_gz_motor_dados_do_termo` | `saida.py:359`, `:383`, `:391`; `motor_termo.py:38` | `test_r3_cancelamento_assinado_pelo_motor` |
| Some "vaga de substituição" (telas, JS, mensagens, glossário: "trocas: restam N") | `porta_unica.py`, `controllers/porta_unica.py`, `telas_r3.xml`, `correcao.js` | `test_o4a_porta` (ajustado), `test_r4_editar` (ajustado) |
| Decisão 5: `CAMPOS_DEPENDENTE` NÃO mudou (o balcão continua sem pedir sexo) | — | — |

**Vermelho no antigo.** `test_f3_e5_balcao.py` no worktree `/home/claude/wt/f3e5_prova_0a1`
(`0a16b03` + só o arquivo): **9 testes, 7 falhas + 2 erros** (`/home/claude/logs/f3e5_verm0a1_1215_145957.log`).

**Testes antigos ajustados (comportamento decidido):** frases do motor com o nome inteiro e
"troca" (`test_0512_integ`, `test_o4a_porta`), a versão devolvida nas confirmações
(`test_0512_correcao1`/`2`, `test_0512_integ`, `test_o4a_porta`), a janela chamada como
recepcionista (`test_0512_correcao1`/`2`), "trocas: restam 2" e "a volta usa uma troca"
(`test_o4a_porta`, `test_r4_editar`), R1/R2 em `test_f3_e3_ponte`. A fotografia O3 do caso
`troca_com_trocas_esgotadas` foi regravada: **ela já divergia desde a etapa 1 (S1)** e passou
despercebida nos relatórios anteriores (`f3e2_suite_1215_132341.log`, linha 29422).

## 2. C2 — revisão (`REVISAO_F3.md`) e Q-A/Q-B/Q-C do dono

| Achado | Correção (arquivo:linha) | Teste (vermelho no `0a16b03`) |
|---|---|---|
| BUG-1 (P1) chave do termo previsível/escolhida pelo canal | O motor faz a chave do termo a partir do próprio termo (`Ator.termo`); a do canal só `uuid4().hex`, nunca `termo:`; a chave de outra ação/vínculo é recusada (`chave_invalida`), nunca devolve o resultado alheio. O adaptador do termo não passa chave; a do balcão vira sha256 do código. `familia_motor.py:61`, `:215-226`; `familia_ato.py:42`; `motor_termo.py` (efeito); `motor_balcao.py:45` | `test_bug1_a_chave_do_termo_nao_e_do_canal`, `test_bug1_a_chave_de_outro_ato_nao_devolve_o_resultado_dele` |
| BUG-2 (P1 latente) desfazer saída com multa própria | A multa da mesma saída não é "último fato"; o desfazer cancela a fatura em rascunho (ou grava `multa_resolvida` na emitida) e a S2g ignora a multa resolvida. `vinculo_excecoes.py:99`, `:122`; `vinculo_multa_aberta.py:118` | `test_bug2_qa_sair_com_multa_desfazer_e_incluir` |
| BUG-3 (P1 latente) três respostas para a multa própria | Regra única `_gz_multa_propria_na_saida` (exceções: troca no mesmo termo, saída não escolhida, cascata, isenção, falecimento, reajuste) — chamada pela prévia do motor, pela `_gz_previa_alteracao` (antes 0 fixo) e pelo efeito; o balcão mostra a multa na revisão do Editar; a S2d grava `gz_troca_no_termo` de verdade (etapa C). `vinculo_contrato.py:773`, `:801`; `alteracao_contrato.py:489`; `familia_motor.py` excluir/alterar; `editar.py:700` | `test_bug3_previa_do_motor_previa_da_alteracao_e_efeito_dao_o_mesmo`, `test_bug3_excecoes_valem_na_previa` (+ guarda `test_bug3_troca…`, verde nos dois) |
| BUG-4 (P2) termo de inclusão em voo de família encerrada | só registra, como antes. `motor_termo.py:88` | `test_bug4_inclusao_em_voo_de_familia_encerrada_so_registra` |
| BUG-5 (P3) termo autoriza qualquer ação | `_gz_motor_termo_autoriza(..., acao)`. `familia_motor.py:357`; `motor_termo.py:169` | `test_bug5_o_termo_so_autoriza_a_acao_dele` |
| BUG-6 (P3) S2g sem linhagem | domínio `_gz_dominio_eventos_familia`. `vinculo_multa_aberta.py:111` | `test_bug6_multa_de_dependente_trava_depois_da_transferencia` |
| BUG-7 (P3) multa sem produto some | **não feito** (ver §5) | — |
| ENG-1 | novo cenário: o MESMO vínculo ativo em outra família + termo assinado sem efeito → `efetivar(Ator.termo)` recusa `nao_encontrado` | `test_eng1_o_termo_velho_nao_tira_quem_esta_ativo_em_outra_familia` |
| ENG-2 | a janela "Tirar do contrato" com multa própria (S2): a frase do motor tem de aparecer | `test_f3_canal.test_tirar_do_contrato_pela_janela_usa_o_motor` (refeito) |
| ENG-3 | o motor passou a dizer a mensalidade da família que recebe (§1.5 item 6) e o teste a exige | `test_f3_canal.test_janela_mostra_a_previa_do_motor` (refeito); `familia_motor.py:778` |
| Q-A (dono) | a S9 só vai à produção NESTE pacote (C + desfazer com multa); o ciclo inteiro tem teste | `test_bug2_qa_…` |
| Q-B (dono) | a recusa da multa de dependente em aberto diz de quem é e vale para receber alguém de outra família. `vinculo_multa_aberta.py:139`; `vinculo_contrato.py` (2 pontos); `familia_frases.RECUSAS["cobranca_em_aberto"]` | `test_qb_mudar_de_titular_para_familia_com_multa_diz_de_quem` |
| Q-C (dono) | `excluir` com `isentar` (só gestor, motivo obrigatório `isencao_sem_motivo`); o termo guarda motivo e quem (`gz_motor_isencao`, `_gz_motor_termo_gerado`); na assinatura sai sem a multa e o histórico registra. `familia_motor.py:391`, `:594`; `motor_termo.py:53`, `:102`, `:180` | `test_qc_isentar_so_o_gestor_e_com_motivo`, `test_qc_a_isencao_do_gestor_vale_na_assinatura_com_o_motivo` |

**Vermelho no antigo:** `test_f3_c2_revisao.py` + `test_f3_c2_termos.py` no `0a16b03`: **13 testes,
7 falhas + 4 erros** (`/home/claude/logs/f3c2_verm0a1_1215_154000.log`); os 2 verdes são a guarda
da troca (BUG-3) e o ENG-1 (este se prova pelo mutante).
**Mutantes M1/M2/M3 do revisor** plantados numa cópia (`/home/claude/wt/f3c2_mut`): os 3 testes ENG **falham** (`/home/claude/logs/f3c2_mut_1215_154058.log`: 3 falhas de 3); sem os mutantes, verdes.

## 3. Fontes de verdade

| Regra | Dono |
|---|---|
| Porta de família no balcão | `gz.clinica.familia` (`previa`/`efetivar`), com `Ator.balcao` (`gz.recepcao.porta._gz_ator_motor`) |
| Papel do usuário do balcão | `_gz_ator_papeis` (balcão: `res.users._gz_rc_eh_recepcao`) |
| Termo de saída da família esperando assinatura | recusa `termo_aberto` no motor; dado: `_gz_saidas_abertas_da_familia` (balcão) pelo despacho `_gz_motor_termo_aberto` |
| Frases do "Sair do convênio"/"Virar titular" | `familia_frases.frases_saida_por_si` (as do balcão saíram) |
| Termo da FR14 / pedido do Editar (etapa "termo") | `_gz_motor_gerar_termo` → `motor_balcao._gz_rc_termo_da_saida` / `gz.recepcao.editar._gz_motor_pedido` → `_gz_montar` (um pedido só para incluir e alterar, R1) |
| Alteração (Editar) | `_gz_previa_alteracao`/`_gz_aplicar_alteracao` (núcleo), pela ação `alterar` |
| Multa própria na saída | `_gz_multa_propria_na_saida` (prévia do motor, prévia da alteração, efeito) |
| Troca no mesmo termo / herança | `gz_motor_troca` → `gz_troca_no_termo`; `_gz_herdar_permanencia_da_troca` |
| Encerrar o que perdeu o sentido | `_gz_encerrar_abertos_da_familia(motivo, vinculos=None)` (4 módulos) |
| Chave contra clique duplo | motor (`CHAVE_DO_CANAL`, termo pela própria chave); `gz.clinica.ato._gz_ler(chave, acao, vinculo)` |
| Isenção da multa própria | `excluir` + `isentar` (gestor) → `gz_motor_isencao` → `MARCA_ISENCAO` |
| Multa em aberto (S2g) com linhagem e resolução | `_gz_multas_de_dependente_em_aberto`; quem deve: `_gz_quem_deve_multa_de_dependente` |
| Texto de resultado/recusa no balcão | `familia_frases.texto_resultado` (as cópias "Não deu para…" saíram) |

## 4. Números

- Testes-alvo da C (`f3e3_alvo_1215_145949.log`): 501 testes; as falhas eram de expectativa
  (ajustadas) e duas `TestO1dCorridaFamilia` (tag `gz_o1d`, fora da suíte padrão; cenário sem data
  de nascimento — não rodam na linha de base). Rodada dos ajustados: **59 testes, 0 falha**
  (`f3e3_alvo2_1215_152834.log`).
- Testes-alvo da C2 (`f3c2_alvo_1215_153952.log`, tags gz_f3, gz_f3_e5, 0512 integ/corr1, o4a, fr14, o2e, o3t2): **152 testes, 0 falha, 1 erro** — o erro era o cenário do teste (`gz_falecimento_informado` é data); corrigido: `f3c2_bug3b_1215_155110.log` verde, e no `0a16b03` falha pelo motivo certo (`60.0 != 0.0`, `f3c2_bug3_verm_1215_155246.log`).
- Suíte dos 8 módulos sobre `1199cce` (C) (`f3e3_suite_c_1215_153451.log`): **4089 testes, 9 falhas + 9 erros**; fora da linha de base só `TestR1RpcPortal.test_varredura_publicos_com_sudo` (o `sudo` no `action_aprovar` público que a S2e acrescentou).
- Suíte dos 8 módulos sobre `a6251ce` (C2) (`f3c2_suite_1215_155448.log`): **4102 testes, 9 falhas + 9 erros**; fora da base, a mesma `test_varredura_publicos_com_sudo`. Corrigida em `d64637c` e conferida: `f3c2_rpc_1215_170444.log` (RPC + gz_f3_e5 + fr15: **25 testes, 0 falha**). As outras 17 são da `linha_de_base_0512a_falhas.txt`: **nenhuma falha nova**.
- Verificadores: `lint.py --linha-de-base` **duplicação nova 0, 432 → 429 grupos**; `lint.py`
  versão × CHANGELOG limpo nos módulos tocados; `verificar.py` só os 4 falsos positivos conhecidos;
  `detectar_colisoes.py` nenhuma perigosa; `auditar_odoo.py` 4 achados, os mesmos de antes.
- Tours do balcão (SEM_PT=1, tags dos `test_*_tours.py`, sobre `a6251ce`; `f3c2_tours_1215_170435.log`): **475 testes, 1 falha** — a mesma varredura RPC, corrigida em `d64637c`.

## 5. O que ficou aberto

1. **D** (site pelo motor; MCP só leitura + retirar pedido, Q61): não começou.
2. **BUG-7** (multa sem produto de taxa some): não feito; precisa decidir recusar a saída na prévia
   ou criar a tarefa "configurar produto".
3. A conferência ANTES de assinar o termo de exclusão (`editar_r4._gz_rc_conferir_exclusao`)
   continua chamando o núcleo (`_gz_exigir_saida_livre`) e não a prévia do motor: o `Ator.termo`
   só vale para termo assinado. Precisa de um "termo por assinar" no Ator (E7).
4. `_gz_rc_saida_conferir_cancelamento` (a multa do termo mudou) continua no balcão: é a
   comparação "termo desatualizado" da decisão 16 (`gz_previa_assinada`), ainda não feita.
5. O FR14 não mostra prévia com versão: o motor usa a versão da prévia da mesma requisição (Q abaixo).
6. Duplicação antiga notada: `_motor_titular_do` (motor) × `_gz_vinculo_titular_da_familia`
   (adesão). Fica para a E7.
7. Worktrees de prova: `/home/claude/wt/f3e5_prova_0a1`, `/home/claude/wt/f3e3_suite_c`,
   `/home/claude/wt/f3c2_mut` (podem ser removidos).

## 6. Decisões para o dono

**Q · O "Tirar dependente" (FR14) passa a mostrar a prévia do motor (multa, mensalidade) antes de
gerar o termo, com a versão?** Hoje a tela marca quem sai e gera o termo; o motor confere todas as
regras sob a trava, mas a versão é a da mesma requisição.
➡️ Recomendo: sim, na E7 — um passo "o que vai acontecer" igual ao do "Sair do convênio".

**Q · BUG-7: multa própria sem o produto de taxa no plano.**
➡️ Recomendo: a prévia recusa ("o plano não tem o produto da taxa: fale com o gestor") — cobrar
em silêncio nada é pior que travar uma saída rara.
