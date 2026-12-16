# Obra ARQ · F3 etapa 2 — motor de família — relatório

Ramo `arq_f3_motor` (worktree `/home/claude/wt/arq_f3_motor`), a partir de `c39c2a5`.
Pedido: `/home/claude/obra/F3_etapa2_pedido.md`.

**Até onde foi: A e B (E3) inteiras, verdes, com commit e push. C (E5, balcão) e D (site, MCP) não
começaram.** Parei ao fim de uma etapa inteira. O balcão é grande: são 116 ocorrências de
"substitu…" só no `gz_portal_recepcao`, e a inclusão do balcão monta um pedido próprio (`editar._gz_montar`).
Começar o C agora deixaria a etapa pela metade. Ver §5.

| Commit | Etapa | Conteúdo |
|---|---|---|
| `32cc5dd` | A | decisões 1, 2 e 4 do dono, com testes; a prova do vermelho de `test_f3_sabatina` refeita |
| `0a16b03` | B / E3 | a ponte dos termos (o efeito do termo assinado passa pelo motor) e ODO-2; versões e CHANGELOG |

Versões: gz_clinica **19.0.85.15.0**, gz_contratos_clinica **19.0.2.36.0**, gz_contratos
**19.0.1.13.1**, gz_portal_recepcao **19.0.6.41.3**. Não há migração: as duas colunas novas do termo
nascem vazias. Ramo empurrado: `origin/arq_f3_motor` em `0a16b03`.

---

## 1. Etapa A: decisões do dono de 15/12

| Decisão | O que ficou | Onde (arquivo:linha) | Teste: antigo → novo |
|---|---|---|---|
| 1. A troca dentro do limite paga a taxa de inclusão | Já era assim; não mudei nada. | `vinculo_contrato.py` (`_gz_incluir_dependente`, `_gz_evento("inclusao", valor=taxa)`) | `TestF3DecisoesDono.test_decisao_1_troca_dentro_do_limite_paga_a_taxa`: **verde no `c39c2a5`** (confirmação). Prova de que o teste pega o erro: com a mutação "troca não paga a taxa" no `c39c2a5`, falha (`f3e2_vermc39_1215_125020.log`). |
| 2. A multa de dependente em aberto trava só a inclusão; a readesão segue a D5 | **Mudou.** Uma regra única separa a multa **do contrato atual** da multa de **contratos anteriores**. A do contrato atual trava a inclusão (S2g). A de contrato encerrado não trava a readesão nem o dependente que volta junto: vai à fila "a conferir" do gestor (D5) e sai dela quando o gestor resolve. | `gz_clinica/models/vinculo_multa_aberta.py:100` (`_gz_multas_de_dependente_em_aberto`), `:121` (S2g lê só a do contrato atual), `:154`/`:171` (`gz_multas_em_aberto` inclui as de dependente anteriores; o registro do gestor fica no vínculo do dependente) | `test_decisao_2_readesao_nao_trava_e_a_multa_vai_ao_gestor`: **vermelho no `c39c2a5`** (`False != 'a_conferir'`: a D5 não via a multa do dependente; e a inclusão no contrato novo dava "cobrança da família em aberto"), verde agora. Guarda `test_decisao_2_no_contrato_atual_trava_so_a_inclusao`: verde nos dois. |
| 3. S2f: fatura em rascunho no titular | Já era assim; Asaas por unidade fica fora. | `vinculo_contrato.py` (`_gz_registrar_multa_propria` → `_gz_faturar`) | coberto por `test_s2_…` |
| 4. A multa própria do dependente só vale no plano proporcional | Já era assim (`_gz_multa_propria` exige `multa_modelo == "proporcional"`; a multa fixa é da família). | `vinculo_contrato.py:819` | `test_decisao_4_plano_de_multa_fixa_nao_gera_multa_por_dependente`: **verde no `c39c2a5`** (confirmação). Com a mutação `!= "nenhuma"` no `c39c2a5`, falha (`(60.0, '') != (0.0, 'sem_multa_no_plano')`). |
| 5. O balcão não passa a pedir sexo | Nada mudou nesta etapa: `CAMPOS_DEPENDENTE` fica para o E5. | — | — |

**Prova do vermelho de `test_f3_sabatina`, refeita.** Worktree `/home/claude/wt/f3_prova_6c7`
(`6c73d8e`, o commit antes do motor), só com o arquivo de teste novo. Resultado: **15 testes
coletados, 3 falhas e 10 erros**, em `/home/claude/logs/f3e2_verm6c7_1215_124823.log`. Só dois
passam no código antigo: a guarda `test_sem_clausula_nada_muda` e a confirmação da decisão 1. A
prova da etapa 1 tinha coletado 0 testes porque o worktree auxiliar ficava em `/tmp/...-home-claude...`.

## 2. Etapa B: E3, a ponte dos termos

| Item | Onde (arquivo:linha) | Teste |
|---|---|---|
| Adaptador único (REV-2): `gz.contrato._gz_motor_efeito_do_termo` chama `efetivar(acao, vínculo, Ator.termo(termo), dados, SEM_PREVIA, chave="termo:<termo>:<vínculo>")` para cada vínculo tocado. Se o motor recusa (`ok=False`), vira `UserError` com o texto, e o efeito fica "falhou" com tarefa. | `gz_contratos_clinica/models/motor_termo.py:95` | todos de `test_f3_e3_ponte.py` |
| `_gz_efeito_exclusao` e `_gz_efeito_inclusao` chamam o adaptador. A conferência BUG-06 (titular com falecimento) passou para dentro do motor. | `contrato_clinica.py:433`, `:441` | `test_o1e_falecimento_termo` (4 testes) verde pelo motor |
| Que ação cada termo faz: `gz_motor_acao`/`gz_motor_motivo` (campos novos, gravados só pelo sistema) e os despachos `_gz_motor_acao_do_termo`/`_gz_motor_motivo_do_termo`. Todo termo de inclusão vira "incluir". O termo de exclusão automático, sem ação, só registra (como antes). | `motor_termo.py:43-93` | — |
| Termos em voo do balcão: as marcas da área viram a ação do motor. Termo de exclusão com motivo = `excluir`; `gz_rc_pelo_proprio` = `sair_proprio`; `gz_rc_para_ser_titular` = `virar_titular`. | `gz_portal_recepcao/models/editar_r4.py:91`, `porta_unica.py:757` | `test_0512_correcao1/2`, `test_o2e_portal_exclusao`, `test_fr14_saida`, `test_r4_editar`, `test_o4a_porta`: verdes |
| O efeito próprio da área saiu: a gravação de `editar_r4._gz_efeito_exclusao` e as chamadas a `gz_sair_pelo_proprio`/`gz_sair_para_ser_titular` em `porta_unica._gz_efeito_exclusao`. Na área ficam o lembrete da cooperativa e o resultado que ela mostra. | `editar_r4.py:103`, `porta_unica.py:770` | idem |
| No motor, o termo assinado (`Ator.termo`) faz o efeito. `excluir` = a saída pelo `write` de sempre, sem segundo termo. `virar_titular` = sem termo automático a mais. `incluir` = confere que o termo ainda vale, e a entrada continua na aprovação; vale também com o titular aguardando aprovação (`_motor_linha_vale`). | `gz_clinica/models/familia_motor.py:374`, `:602`, `:654`, `:721`, `:740` | `test_excluir_pelo_motor_…`, `test_virar_titular_…`, `test_termo_de_inclusao_reaplicado_faz_uma_vez` |
| `_gz_motor_termo_autoriza`: só o termo assinado, ainda sem efeito, e só sobre a família dele. | `motor_termo.py:129` | `test_dependente_que_mudou_de_familia_nao_sai_pelo_termo_velho` (guarda) |
| Nada de "módulo dos termos não instalado" com o `gz_contratos_clinica` instalado. Sair pelo próprio e virar titular geram aqui o termo de exclusão em nome do dependente (Q49/Q54/Q65). `_gz_pedir_saida_por_termo` (ARQ-Q57) gera o termo quando a Gestão de Contratos não está instalada; quando está, ela gera o dela, como hoje. | `motor_termo.py:145`, `:156`, `:173` | `test_sair_pelo_proprio_…`, `test_virar_titular_…`, `test_excluir_…`: os 7 verdes **sem o balcão** (`f3e2_e3_sem_balcao_1215_131915.log`) e com ele (`f3e2_alvo`) |
| Incluir sem pedido. A geração do termo de inclusão é do pedido (`gz_clinica_adesao`/balcão). A recusa agora diz o caminho certo (`incluir_pelo_pedido`), não "módulo não instalado". | `familia_motor.py:364`, `familia_frases.py:57` | `test_incluir_sem_pedido_nao_fala_em_modulo_dos_termos` |
| ODO-2: um erro de concorrência no efeito sobe e o Odoo repete a requisição; antes virava "falhou". Usa a regra única `gz_sign.isolamento.gz_sign_concorrencia`. | `gz_contratos/models/contrato.py:28`, `:903` | `test_concorrencia_no_efeito_sobe` |
| Termo assinado 2× faz o efeito 1× (a chave `termo:<termo>:<vínculo>`, resultado com `repetido=True`). | `motor_termo.py:116` | `test_termo_de_inclusao_reaplicado_faz_uma_vez` |

**Vermelho no antigo.** Os 7 testes de `test_f3_e3_ponte.py` no worktree
`/home/claude/wt/f3_prova_c39` (`c39c2a5`), instalando só o `gz_contratos_clinica`, dão **6 falhas e
1 erro** (`f3e2_e3_vermc39_1215_132112.log`). O motor recusava `sem_modulo_termos`, e
`_gz_motor_efeito_do_termo` não existia. Ressalva: no antigo, `test_concorrencia_no_efeito_sobe` e a
guarda falham já no pedido do termo (sem a ponte), então não isolam a regra ODO-2.

## 3. Fontes de verdade

| Regra tocada | Dono |
|---|---|
| Multa de dependente em aberto, do contrato atual × de contratos anteriores | `gz_clinica` `_gz_multas_de_dependente_em_aberto` (`vinculo_multa_aberta.py:100`) |
| S2g (trava a inclusão) | `_gz_multa_de_dependente_em_aberto`, que lê a regra acima |
| D5 (readesão: vai ao gestor, não trava) | `gz_multas_em_aberto`, que lê a regra acima |
| Multa própria só no plano proporcional | `_gz_multa_propria` |
| Efeito do termo assinado na família | o motor `gz.clinica.familia.efetivar` com `Ator.termo`; o adaptador único é `gz.contrato._gz_motor_efeito_do_termo` |
| Que ação um termo faz | `gz_motor_acao` + o despacho `_gz_motor_acao_do_termo` (a área só traduz as marcas dela) |
| Texto do motivo da saída pelo termo | `_gz_motor_texto_do_termo` (os dois textos eram repetidos em `editar_r4` e `porta_unica`) |
| O termo vale sobre este vínculo? | `_gz_motor_termo_autoriza` (`gz_contratos_clinica`) |
| Termo de saída assinado pelo dependente | `_gz_motor_termo_de_saida` → `_gz_termo_novo` / `_gz_termo_assinante` (os de sempre) |
| Concorrência que não se engole | `gz_sign.isolamento.gz_sign_concorrencia` (reusada, não copiada) |
| Recusa "incluir pelo pedido" | `familia_frases.RECUSAS["incluir_pelo_pedido"]` |

## 4. Números

- **Testes-alvo** (`/home/claude/logs/f3e2_alvo_1215_125423.log`; tags gz_f3, o1e, o2d, 0512
  corr1/corr2/integ, 0811, o2e, o4a, fr4, fr14, s_c, o2c): **473 testes, 0 falhas, 1 erro**. O erro
  era o nome de um campo no meu teste (`sem_troca` → `gz_sem_troca`); corrigido e confirmado em
  `f3e2_e3_sem_balcao` (7/7).
- **Suíte dos 8 módulos clínicos** (`/home/claude/logs/f3e2_suite_1215_132341.log`, sobre `0a16b03`):
  **4080 testes, 9 falhas + 9 erros**, todos (17 nomes) da `linha_de_base_0512a_falhas.txt`:
  **nenhuma falha nova**. Na etapa 1 eram 4069 testes, com 11 falhas + 9 erros, duas delas RPC já
  corrigidas no `c39c2a5`. Os 11 testes novos (4 das decisões e 7 do E3) estão verdes.
- **Verificadores** (no `0a16b03`):
  - `lint.py --linha-de-base`: **duplicação nova 0**, e caiu de **433 para 432 grupos** (os textos do
    motivo da saída, que eram repetidos, foram juntados).
  - `lint.py` (versão × CHANGELOG): os 4 módulos tocados estão limpos.
  - `verificar.py`: os 4 que "derrubam" são os falsos positivos já conhecidos (`gz_portal_recepcao.acao` ×3,
    `gz_clinica.action_gz_abrir_origem`).
  - `detectar_colisoes.py`: nenhuma colisão perigosa.
  - `auditar_odoo.py --ordem --related --acl --views`: 4 achados, os mesmos de antes.

## 5. O que ficou aberto

1. **E5, balcão (C), não começado.** Os controladores ainda chamam as funções antigas. Continua
   "vaga de substituição" nas telas e controladores da área. `_gz_validar_efeito_exclusao` →
   `_gz_rc_conferir_exclusao` ainda confere antes da assinatura com regra própria (deveria ser a
   prévia do motor com `Ator.balcao`). S2d/e (troca no mesmo termo: a marca `gz_troca_no_termo` e a
   herança `gz_permanencia_desde`) ainda não é acionada por ninguém. `CAMPOS_DEPENDENTE` (decisão 5)
   também fica para o E5.
2. **A geração do termo de inclusão pelo motor** (`_gz_motor_gerar_termo("incluir")`) é do dono do
   pedido: `gz_clinica_adesao`/balcão, no E5/E6. Sem isso, `incluir` com `Ator.balcao`/`interno`
   recusa `incluir_pelo_pedido`.
3. **D (site e MCP)**, não começado.
4. **Termo de adesão e de cancelamento** não passam pelo motor. O E3 cobriu as quatro ações do
   pedido (sair pelo próprio, virar titular, incluir, excluir). O cancelamento do balcão
   (`saida._gz_efeito_cancelamento`) é do E4/E5.
5. **`gz_previa_assinada` (decisão 16 do desenho)** não está feito. O termo guarda a ação e o
   motivo, mas não a prévia assinada; a comparação "termo desatualizado" fica para depois.
6. Os worktrees de prova `/home/claude/wt/f3_prova_6c7` e `/home/claude/wt/f3_prova_c39` ficaram
   (destacados, sem commit). Podem ser removidos com `git worktree remove`.

## 6. Decisões para o dono

**Q · A inclusão de dependente pedida pelo backend (motor) sem pedido do site/balcão.**
Hoje, "incluir" pelo motor recusa com "faça pelo pedido de inclusão (Editar contrato ou o link do
site)". Quem cria o pedido, o termo e a aprovação é o `gz_clinica_adesao`/balcão.
➡️ Recomendo: no E5, o motor gera a inclusão **pelo pedido de inclusão do balcão** (o mesmo de
"Editar contrato"), sem um terceiro caminho no núcleo.

**Q · O termo de exclusão gerado antes da mudança de titular e assinado depois.**
Hoje, o termo assinado só registra: quem mudou de família não é tocado e o efeito fica "executado".
➡️ Recomendo: manter, e no E5 encerrar sozinho o termo de saída aberto quando a pessoa muda de
família (o `_gz_encerrar_abertos_da_familia` que já existe).

**Q · O termo de cancelamento assinado passa pelo motor já no E5 (balcão) ou no E4 (backend, "termo antes")?**
➡️ Recomendo: no E5, junto com o balcão, que é quem gera hoje o termo de cancelamento com efeito
(`saida._gz_efeito_cancelamento`). O "Cancelar contrato" do backend com termo antes continua sendo o E4.
