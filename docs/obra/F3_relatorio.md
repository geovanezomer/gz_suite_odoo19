# Obra ARQ — F3: o MOTOR DE FAMÍLIA — relatório

Ramo `arq_f3_motor` (worktree `/home/claude/wt/arq_f3_motor`), a partir de `6c73d8e` (obra0512a + F2
+ verificador de duplicação). Desenho seguido: `05_desenho_motor.md` + `06_revisao_desenho.md`
(REV-1, REV-3, REV-5, REV-8, REV-11, REV-13 incorporadas) + sabatina S1–S10 (PEDIDOS_ARQ).

Até onde foi (prioridade do pedido): **(1) E0–E2 parcialmente + as operações de hoje no motor: feito;
(2) regras da sabatina: feitas no núcleo, com S2d/e e S2f com pendência; (3) canais: o backend
(janelas) migrado; balcão, site, MCP NÃO; (4) D2 continua só registrando (nada ligado).** Parei
numa etapa completa e verde em vez de abrir o balcão pela metade.

## Commits

| Commit | Etapa | Conteúdo |
|---|---|---|
| `778bf2e` | E1 + E2 + sabatina | o motor ao lado, as regras transversais, a multa por pessoa, a cláusula S9 |
| `01a6969` | canal backend | as janelas do backend chamam o motor |
| `c39c2a5` | correção | `@api.private` de `gz_calcular_multa` (a varredura RPC pegou) |

## 1. E1 — o motor ao lado (forma nova, delegando)

| Item | Onde (arquivo:linha) | Teste (vermelho no antigo → verde) |
|---|---|---|
| `Ator` (interno, balcão, público pela prova, termo, sistema; sem `__eq__`) | `gz_clinica/models/familia_ator.py` | `test_f3_motor.py` (o antigo não tem o módulo: ImportError na carga — provado: `/home/claude/logs/f3_vermelho_1215_101614.log`) |
| Porta única `gz.clinica.familia`: `acoes` / `previa` / `efetivar` (`@api.private`) | `familia_motor.py:144`, `:161`, `:191` | `TestF3Contrato.test_previa_tem_todos_os_campos_em_toda_acao`, `test_resultado_tem_todos_os_campos` |
| CATÁLOGO: excluir, sair_proprio, virar_titular, mudar_titular, incluir, cancelar (pedido/falecimento), transferir (óbito/separação/outro), desfazer_saida, desfazer_cancelamento, carregar (só o sistema) — cada uma DELEGA à regra de hoje | `familia_motor.py:94` + `_acao_*` | `test_previa_do_excluir_e_a_de_hoje` (frases = `_gz_previa_saida`) |
| Autorização nas 3 portas antes do `sudo` (REV-1): papel pelo Ator (`env.su` não conta), unidade (`convenio_company_id ∈ ator.unidades`), escopo do público; "não existe" = "não é seu" byte a byte | `familia_motor.py:282` (`_gz_ator_papeis`, despacho), `:309` (`_motor_autorizar`) | `test_nao_existe_e_nao_e_seu_sao_o_mesmo_dicionario`, `test_acoes_da_linha_com_o_papel`, `test_carregar_so_o_sistema` |
| D1 trava: advisory lock por titular + toque + `FOR NO KEY UPDATE`, tudo sob `lock_timeout` 5 s, em ordem de id (REV-13); `LockNotAvailable` → `familia_ocupada` (termo/sistema deixam subir) | `familia_motor.py:404` | `TestF3ChaveETrava.test_familia_ocupada_desiste_sem_gravar` (outra conexão segura a família) |
| Versão (sha256: a versão da alteração + linhas com pendentes + último evento + dia da unidade + ação/dados; motivo fora) | `familia_motor.py:437` | `test_versao_mudou_recusa_sem_gravar` |
| D4 chave: `gz.clinica.ato` (chave + resultado, só ok=True; `ON CONFLICT DO NOTHING`; expurgo 90 dias) | `familia_ato.py`, `data/familia_ato_cron.xml` | `test_clique_duplo_faz_uma_vez`, `test_recusa_nao_prende_a_chave` (REV-3) |
| Recusa devolvida (`ok=False`), efeito num savepoint (a regra que recusa no meio desfaz tudo); sistema deixa o erro subir | `familia_motor.py:191-251` | `test_efetivar_sem_chave_ou_versao_nao_grava` |
| Canal no histórico (`gz.clinica.vinculo.evento.canal`, pelo Ator no contexto — o cliente não forja) | `familia_motor.py:120` | `test_canal_vai_no_historico`, `test_fabrica_grava_pelo_motor` |
| Q62: dependente falecido (confirmado) sai pela recepção, sem termo, sem gastar troca | `familia_motor.py:561` | `TestF3DependenteFalecido` ×2 |
| Fábrica: `fabrica.vinculo` grava por `efetivar("carregar", Ator.sistema(env, "teste"))` | `gz_clinica/tests/fabrica.py` | toda a suíte (os ~330 vínculos de teste passam pelo motor) |
| Frases/RECUSAS num arquivo só; as donas pegam o texto daqui (REV-11): `TEXTO_MUDOU_CONTRATO`, `TEXTO_EXCLUSAO_GESTOR`, a recusa neutra, "só adulto" (`_gz_recusa_titular_adulto` devolve o código), "Tirar do contrato" no titular | `familia_frases.py`, `vinculo_titular_adulto.py:70` | — |
| Constantes da trava com dono: `TRAVA_FAMILIA`, `ESPERA_TRAVA_FAMILIA` → `familia_trava.py` (os antigos importam) | `familia_trava.py` | — |

## 2. E2 — regras transversais

| Regra | Onde | Teste |
|---|---|---|
| R1/D8: "hoje" da UNIDADE (`_gz_hoje_do_vinculo`; saíram os 8 `context_today` do contrato e o do assistente de cancelamento; `gz_calcular_multa` usa a unidade) | `vinculo_contrato.py:103`; `wizard/contrato_wizards.py` (`_default_data`) | `TestF3RegrasTransversais.test_d8_multa_no_dia_da_unidade_as_23h30` (antigo: 0,0; novo: 60,1) |
| `_gz_empresa_do_vinculo` passa a chamar `_gz_empresa_da_regra` (uma regra da unidade) | `vinculo_mudar_titular.py` | — |
| R3: uma fórmula de troca `regra_troca` (gravação e prévia) | `vinculo_contrato.py:40`, `:478`, `:639` | `test_s1_troca_acima_do_limite_entra_com_a_taxa`, `test_trocas_esgotadas_na_previa` (ajustado) |
| Limite de dependentes: um texto (RECUSAS `limite_dependentes`) na gravação e na prévia; `gz_previa_entrada` devolve `codigo` | `vinculo_contrato.py` | suíte |
| A palavra é "troca" (saiu "substituição"/"vaga de substituição" do núcleo: prévias S1/S4, mudar titular, transferência, histórico, alerta, plano, wizard) | `vinculo_confirmacao.py`, `vinculo_mudar_titular.py`, `vinculo_transferencia.py`, `vinculo_titular_adulto.py`, `vinculo_contrato.py`, `plano_comercial.py` | `test_palavra_e_troca` |

## 3. Sabatina 06/12 (no núcleo; o motor lê a mesma regra)

| Regra | Onde | Teste |
|---|---|---|
| S1 troca acima do limite NÃO recusa: entra a mais, com a taxa de inclusão; frase na prévia | `vinculo_contrato.py:478` (`regra_troca`), `familia_frases.frase_troca_sem_vaga` | `test_s1_troca_acima_do_limite_entra_com_a_taxa` (antigo: UserError) |
| S2/S4/S7 multa PRÓPRIA do dependente: permanência da entrada dele (`gz_permanencia_desde` ou a inclusão), mensalidade dele × meses que faltam (mês começado inteiro), 7 dias da entrada dele | `vinculo_contrato.py:801` (`_gz_multa_propria`), `:64` (campo) | `test_s2_…`, `test_s7_…` |
| S2 saída não travada; cobrança à parte: fatura no titular (`_gz_faturar`) + evento "multa" no vínculo dele | `vinculo_contrato.py:756`, `:782` | `test_s2_dependente_com_clausula_paga_os_meses_que_faltam` |
| S2c/S10 sem multa (a pedido próprio, mudar de titular, virar titular: `gz_sem_troca`); S10 herda `gz_permanencia_desde` | `vinculo_contrato.py:756`, `vinculo_mudar_titular.py:287` | `test_s2c_…`, `test_s10_…` |
| S6 cancelamento = soma por pessoa (`gz_multa_por_pessoa`); sem cláusula, igual ao de antes; a cascata não cobra de novo (`gz_cascata_familia`) | `vinculo_contrato.py:706`, `:713`; `paciente_convenio.py:185`; aceite movido para `_gz_multa_da_familia` (`aceite_contrato.py:326`) | `test_s6_cancelamento_soma_por_pessoa` |
| S5 quem volta começa do zero (data e permanência) | `vinculo_contrato.py` (`_gz_incluir_dependente`, reinclusão) | `test_s5_quem_volta_comeca_do_zero` |
| S8 isenção: `MARCA_ISENCAO` (gestor/servidor), falecimento, janela do reajuste | `vinculo_contrato.py:756` | (coberto pela regra; teste próprio: pendência) |
| S9 só com a cláusula: despacho `_gz_tem_clausula_multa_dependente` (núcleo: False); `gz_contratos_clinica`: versão do termo marcada `gz_multa_dependente` + termo de adesão/inclusão assinado | `vinculo_contrato.py:794`; `gz_contratos_clinica/models/multa_dependente.py`, `views/multa_dependente_views.xml` | `test_sem_clausula_nada_muda` |
| S2g multa de dependente em aberto trava a inclusão | `vinculo_multa_aberta.py:100`, `vinculo_contrato.py:460`, `:623` | dentro de `test_s2_…` |
| S3 consultas: a prévia lista (`consultas`); ao sair, ficam particulares (a regra D3 do cancelamento) e voltam se a pessoa voltar | `familia_motor.py` (`_motor_consultas`), `vinculo_contrato.py:255` | `test_s3_consultas_de_quem_sai_ficam_particulares` |
| Prévia do motor mostra a multa por pessoa (`multa.pessoas`) | `familia_motor.py:499` | `test_previa_do_excluir_e_a_de_hoje` |

## 4. Canal migrado: o backend

| Item | Onde | Teste |
|---|---|---|
| Mixin `gz.clinica.familia.janela` (prévia do motor; versão e chave guardadas na janela, `force_save`) | `wizard/familia_janela.py` | `TestF3CanalBackend` |
| "Tirar do contrato" e "Cancelar por falecimento" (`confirmar_acao_wizard`) e "Mudar de titular" (`mudar_titular_wizard`) pelo motor | `wizard/confirmar_acao_wizard.py`, `wizard/mudar_titular_wizard.py`, views | `test_janela_recusa_quando_a_familia_mudou_depois_de_aberta` (antigo: executava), `test_janela_e_motor_dao_o_mesmo_resultado`, `test_tirar_do_contrato_pela_janela_usa_o_motor`, `test_janela_mostra_a_previa_do_motor` |

## 5. Duplicações juntadas

`cpf_valido` (adesão → núcleo `contato.py`), `TEXTO_MUDOU_CONTRATO` (balcão `editar.py` → núcleo),
"Esta pessoa não está entre os seus dependentes." (portal do núcleo e do balcão → `familia_frases`),
os dois textos do "só adulto", "Tirar do contrato no titular", as duas constantes da trava, a
regra da unidade (`_gz_empresa_do_vinculo`). Verificador: **438 → 433 grupos** (linha de base
regravada no commit `778bf2e`); duplicação nova: 0.

## Fontes de verdade (onde cada regra mora depois)

| Regra | Dono |
|---|---|
| A porta de família (o que se pode, prévia, efeito) | `gz.clinica.familia` (`familia_motor.py`) |
| Quem pede / de onde | `familia_ator.Ator`; papéis: `gz.clinica.familia._gz_ator_papeis` (despacho) |
| Frases e recusas da família | `familia_frases.py` (`RECUSAS`, `recusa`, `frase_multa`, `frase_consultas`, `frase_troca_sem_vaga`, `texto_resultado`) |
| Clique duplo | `gz.clinica.ato` |
| Trava da família | `familia_trava.TRAVA_FAMILIA`/`ESPERA_TRAVA_FAMILIA`; motor `_motor_travar` (o `_gz_travar_familia` de sempre continua dentro das regras) |
| "Hoje" do contrato | `_gz_hoje_do_vinculo` → `gz_base.hoje.hoje(env, _gz_empresa_da_regra())` |
| Troca (quantas, a mais) | `vinculo_contrato.regra_troca` |
| Multa da família / por pessoa | `_gz_multa_da_familia` (com o aceite em `aceite_contrato.py`); `gz_calcular_multa`, `gz_multa_por_pessoa` leem dela |
| Multa própria do dependente | `_gz_multa_propria`; quem cobra: `_gz_multas_proprias_da_saida` + `_gz_registrar_multa_propria` |
| Cláusula S9 | despacho `_gz_tem_clausula_multa_dependente` (núcleo) → `gz_contratos_clinica/models/multa_dependente.py` |
| Multa de dependente em aberto (S2g) | `_gz_multa_de_dependente_em_aberto` |
| Saída barrada (Q60) | `_gz_recusa_saida` (texto em `familia_frases`) |
| Só adulto | `_gz_recusa_titular_adulto` (código) / `_gz_exigir_titular_adulto` |
| CPF válido | `gz_clinica/models/contato.cpf_valido` |

## Números de teste

- **Suíte dos 8 módulos** (o mesmo comando da linha de base, `/home/claude/logs/f3_suite_1215_101945.log`,
  sobre `01a6969`): **4069 testes, 11 falhas + 9 erros**. Fora da linha de base
  (`linha_de_base_0512a_falhas.txt`): só `TestRpcContratoClinica.test_api_do_contrato_e_privada` e
  `TestRpcPrivadoClinica.test_varredura_publicos_com_sudo` — as duas pela mesma causa (o
  `@api.private` de `gz_calcular_multa`), corrigida em `c39c2a5` e conferida
  (`/home/claude/logs/f3_rpc_1215_113253.log`: as 2 + os 30 da F3 + 9 = **41 testes, 0 falha**). A da
  base `TestGzPendencias.test_o_ponto_conta_como_isolado_no_catalogo` (gz_base) não roda nesta
  seleção. Resultado: **nenhuma falha nova**.
- Novos: `test_f3_motor` 13, `test_f3_sabatina` 13, `test_f3_canal` 4 = **30, todos verdes**. Conferido
  por nome contra a linha de base (`base0512a_1215_071344.log`): nenhum teste antigo some — só o
  renomeado do balcão (`TestFr15.test_troca_com_as_trocas_esgotadas_e_recusada_antes_de_gerar_termos` →
  `…_entra_a_mais_sem_recusa`) e o que a F2 já mudou para o `gz_base`.
- Testes antigos AJUSTADOS por decisão do dono (S1 e "troca"), cada um com comentário no lugar:
  `test_lote_a3_1211` (CLI-2), `test_o2b_transferencia`, `test_o5b_troca_convenio`, `test_plano_comercial`
  ×2, `test_o3_alteracao_nucleo` (`test_trocas_esgotadas_na_previa`), `test_o2c_titular`,
  `test_o2f_popups` ×3, `test_s_d1_obra2811`, e no balcão `test_fr15`
  (`test_troca_com_as_trocas_esgotadas_entra_a_mais_sem_recusa`) e `test_o4a_porta` (frase do núcleo).
  O helper único da asserção S1: `gz_clinica/tests/comum.py` `afirmar_entra_a_mais`.
- **Vermelho no antigo**: `test_f3_motor`/`test_f3_canal` importam `familia_motor`, que não existe no
  `6c73d8e` — ImportError na carga (`/home/claude/logs/f3_vermelho_1215_101614.log`). Para `test_f3_sabatina`, a rodada
  automática no código antigo (worktree auxiliar do `6c73d8e` com só o arquivo novo) **não coletou os
  testes** (0 testes, duas tentativas: `f3_vermelho_1215_102025.log`, `f3_vermelho2_1215_113931.log` —
  provavelmente o caminho do worktree auxiliar, com `-home-claude`, que o carregador de testes não
  achou). O vermelho de cada um é pelo código antigo: D8 — `gz_calcular_multa` usava
  `context_today` (o dia do usuário em UTC já é o seguinte → 0 meses); S1 — `_gz_incluir_dependente`
  levantava "vaga(s) de substituição"; S2/S6/S7/S2c/S10/S5 — `_gz_tem_clausula_multa_dependente`,
  `_gz_multa_propria`, `gz_multa_por_pessoa` e `gz_permanencia_desde` não existiam (o `patch` cai em
  AttributeError); S3 — a saída do dependente não mexia nas consultas; "troca" — as prévias diziam
  "substituição". Pendência: repetir a prova num worktree em `/home/claude/wt/`.

## Verificadores (no `c39c2a5`)

- `lint.py --linha-de-base`: duplicação nova 0 (433 grupos; eram 438).
- `lint.py`: versão × CHANGELOG sem problema nos 4 módulos tocados (os 15 problemas são de módulos não tocados, iguais aos da F2).
- `verificar.py`: 4 que "derrubam" = os falsos positivos conhecidos (`gz_portal_recepcao.acao` ×3, `gz_clinica.action_gz_abrir_origem`).
- `detectar_colisoes.py`: nenhuma colisão perigosa. `auditar_odoo.py`: 4 achados, os mesmos de antes (conciliação).
- Versões: gz_clinica 19.0.85.14.0, gz_contratos_clinica 19.0.2.35.0, gz_clinica_adesao 19.0.5.50.3,
  gz_portal_recepcao 19.0.6.41.2 (CHANGELOG em todos; sem migração: o campo `gz_permanencia_desde`, o
  `canal` do evento, a marca da versão do termo e a tabela `gz_clinica_ato` nascem vazios).
- Ramo empurrado: `origin/arq_f3_motor` em `c39c2a5`.

## Pendências (descritas, não feitas)

1. **E3 ponte dos termos**: `_gz_motor_termo_autoriza` (despacho) sem implementação — o efeito do termo
   ainda NÃO passa por `efetivar(Ator.termo)`; os efeitos de hoje (balcão `editar_r4._gz_efeito_exclusao`,
   `saida._gz_efeito_cancelamento`, `porta_unica`) continuam. Sem isso, `sair_proprio`/`virar_titular`/
   `incluir` pela recepção no motor recusam `sem_modulo_termos` (só `excluir` gera termo, pelo despacho Q57).
   `gz_previa_assinada` (decisão 16) e REV-2 (`ok=False` → "falhou") vêm junto.
2. **E5 balcão**: os controladores ainda chamam as funções antigas; `_gz_ator_papeis` do balcão, o
   código de ato → chave, `gz.recepcao.ato` → `gz.clinica.ato`. O vocabulário do balcão ainda diz
   "vaga de substituição" (`porta_unica.py:100,447,494,545,699`, `telas_r3.xml:408,418`,
   `controllers/porta_unica.py:29`; testes `test_o4a_porta.py:304-307`, `test_r4_editar.py:146`) — é da
   frente B; a frase certa já está no núcleo.
3. **S2d/e troca no mesmo termo**: a regra está no núcleo (marca `gz_troca_no_termo` tira a multa de quem
   sai; `gz_permanencia_desde` é o campo da herança), mas NINGUÉM ainda põe a marca nem copia a data:
   precisa do termo único de exclusão+inclusão (balcão "Editar contrato", E5).
4. **S2f meio de pagamento**: a multa vira fatura EM RASCUNHO no titular (`_gz_faturar`, a mesma da multa
   da família e das taxas). Pix/boleto "na hora" não foi ligado: a suíte não tem caminho seguro por
   unidade (`gz_clinica_cobranca_balcao` cobra coparticipação da consulta pela emissão rápida;
   `payment_asaas_novo` existe, mas o gateway por unidade está "a conferir").
5. **S8**: isenção da multa própria pelo gestor no motor (`dados.isentar` no `excluir`) não está exposta
   — a regra lê `MARCA_ISENCAO`; teste específico de S8 falta.
6. **Ações sem motor**: `aprovar`, `retirar_proposta`, `religar_cadastro`, `trocar_uc`,
   `trocar_cooperativa`, `conferir_multa`, `resolver_multa_aberta`, `trocar_pessoa`; "Incluir de novo"
   do backend continua no caminho antigo (decisão 5 do desenho manda tirá-lo).
7. **E0** (banco de ~35 casos canal × ação): não feito; o "mesmo resultado em todo canal" está provado só
   para backend × motor.
8. **Frases**: as das ações delegadas ainda são das prévias de hoje (um dono por ação); passam a
   `familia_frases` quando a prévia antiga sair (E7).
9. **Duplicações não juntadas**: `CAMPOS_DEPENDENTE` (site pede sexo e CPF, balcão não pede sexo —
   decisão abaixo), busca de paciente por CPF (3 cópias), `gz_rc_saida_anexar`/`gz_rc_contrato_anexar_papel`
   (balcão, E5).
10. **D2**: continua só registrando (fase 1). Nada ligado.
11. O "Cancelar contrato" do backend continua com efeito na hora (decisão 8 do desenho, termo antes, é E4
    e muda o comportamento — não liguei).

## Decisões que precisam do dono

**Q · S1: a troca DENTRO do limite paga a taxa de inclusão?**
Hoje (e mantido) toda inclusão paga a taxa do plano; S1 só tirou a recusa acima do limite (produção: taxa R$ 0).
➡️ Recomendo: manter (a taxa é da inclusão; a troca só não conta como "a mais").

**Q · S2g × D5: a multa em aberto trava a READESÃO?**
D5 (24/11) mandou não travar a readesão (a multa anterior vai ao gestor); S2g diz que trava readesão e inclusão.
Implementei a trava só para a INCLUSÃO e só pela multa de dependente (S2).
➡️ Recomendo: D5 continua para a multa do contrato encerrado; S2g vale para a inclusão.

**Q · S2f: como cobrar "na hora"?**
➡️ Recomendo: fatura em rascunho no titular (como hoje), e a unidade emite o Pix/boleto pelo
caminho que já cobra no balcão; ligar o Asaas por unidade numa entrega própria, depois de conferir o gateway de cada uma.

**Q · Multa própria no plano de multa FIXA?**
Implementei a multa própria só no modelo proporcional (produção: os 6 planos são proporcionais).
➡️ Recomendo: só proporcional; o fixo é da família.

**Q · `CAMPOS_DEPENDENTE`: o balcão passa a pedir o sexo, como o site?**
➡️ Recomendo: sim — um formulário de dependente só (o motor recebe a mesma pessoa).
