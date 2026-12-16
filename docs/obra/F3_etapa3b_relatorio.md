# Obra ARQ · F3 etapa 3b (C3) — fechar a reauditoria — relatório

Ramo `arq_f3_motor` (worktree `/home/claude/wt/arq_f3_motor`), a partir de `d64637c`.
Pedido: `/home/claude/obra/F3_etapa3b_pedido.md`; reauditoria: `/home/claude/obra/REAUDITORIA_F3.md`.

| Commit | Versões |
|---|---|
| `a3940ff` | gz_clinica 19.0.85.18.0 · gz_contratos_clinica 19.0.2.39.0 · gz_portal_recepcao 19.0.6.44.0 |
| `b663708` | glossário do balcão: "Quem sai:" (a catraca `TestO4aGlossario` reprovava "Sai do contrato") |
| `d3457f8` | testes do balcão ajustados ao passo da prévia (`test_o4a_porta._termo_da_saida`, `test_v_contratos`, `test_op_portas`) |

Sem migração: o campo novo `gz.contrato.gz_motor_troca_ids` nasce vazio; o `gz_motor_troca`
(Boolean) sai — nasceu neste ramo (`1199cce`) e nunca foi publicado.

---

## 1. Decisões do dono (15/12) e achados — o que mudou

| Item | Correção (arquivo:linha) | Teste (vermelho no `d64637c`) |
|---|---|---|
| **1 · REAUD-1 · FR14 com prévia** | "Tirar dependente" ganha o passo "Ver o que vai acontecer": a prévia do motor (`excluir`, com `junto`) mostra as frases (multa, mensalidade, volta) e a versão vai ao `efetivar`. `gz_portal_recepcao/models/saida.py:867` (`_gz_previa_exclusao`), `:893` (`_gz_dados_da_exclusao`, os MESMOS dados na prévia e no salvar), `:967` (`_gz_excluir_pelo_motor(…, versao, isentar)`); `controllers/saida.py:117` (etapa `previa`); `views/telas_saida.xml:93-118`, `:211`. Saiu "Na exclusão de dependente não há multa" e o R$ 0,00 fixo (`saida.py:243` só zera a saída assinada pelo próprio dependente). O termo leva a multa pela regra única: `gz_contratos_clinica/models/motor_termo.py:127` (`_gz_motor_multa_do_termo`), `:139` (`_gz_dados`: o dado `multa` era a multa da FAMÍLIA), `:147` (`_gz_renderizar`: o parágrafo com o valor no fim do texto; o modelo não muda — o padrão do SEG-2). Dono da multa de quem sai: `gz_clinica/models/familia_motor.py:671` (`_gz_multa_da_saida`) | `test_reaud1_tela_termo_e_efeito_dao_a_mesma_multa` (tela = termo = efeito = R$ 60), `test_reaud1_a_versao_que_a_tela_mostrou_vai_ao_efetivar`, `test_reaud1_o_termo_de_exclusao_diz_a_multa_da_previa_e_do_efeito`, `test_reaud1_o_termo_com_a_isencao_do_gestor_diz_que_e_isento` |
| **2 · BUG-7** | a prévia (excluir e alterar) recusa a multa > 0 num plano sem o produto da taxa: recusa nova `multa_sem_produto` (`familia_frases.py:83`); `familia_motor.py:693` (`_motor_recusa_sem_produto`); o dono do produto `vinculo_contrato.py:1221` (`_gz_produto_da_taxa`, que `_gz_faturar` também lê). No termo assinado, a mesma prévia recusa → efeito "falhou" + tarefa | `test_bug7_multa_sem_produto_da_taxa_recusa_na_previa` |
| **3 · REAUD-2 · troca 2×1** | um dono: `vinculo_contrato.py:823` `_gz_pares_da_troca(saem, entram)` — cada entrada isenta UMA saída, a de maior multa (empate: o vínculo mais antigo). Chamam: a prévia da alteração (`alteracao_contrato.py:491`), a do motor (`familia_motor.py` `_acao_alterar_previa`), a marca do termo POR PESSOA (`editar.py:967`, `gz_motor_troca_ids`; o termo refeito leva os mesmos pares `:1112`) e a herança/aprovação (`editar.py:1215`). O efeito isenta só quem está em `troca_ids` (`familia_motor.py:740`). A entrada que não acontece: aprovado com menos gente (`editar.py:1215`) ou pedido recusado/encerrado (`editar.py:1233`, sobre o `_gz_encerrar`, que é o caminho único — inclusive a rotina dos 30 dias) → `vinculo_contrato.py:838` `_gz_cobrar_multa_da_troca_desfeita` (no dia da SAÍDA, pela regra única; uma vez só) | `test_reaud2_cada_entrada_isenta_uma_saida_a_de_maior_multa`, `test_reaud2_troca_desfeita_cobra_a_multa_no_dia_da_saida`, `test_reaud2_sai_dois_entra_um_so_a_maior_multa_vai_em_par`, `test_reaud2_pedido_recusado_cobra_quem_saiu_em_par` |
| **4 · REAUD-3 · desfazer com multa emitida** | `vinculo_excecoes.py:143`: rascunho → cancela; emitida e sem pagamento → `account.move._reverse_moves([...], cancel=True)` (Odoo 19 `account_move.py:5534`: a nota de crédito nasce lançada e conciliada; a fatura fica `reversed`); o histórico diz a nota. Paga, no todo ou em parte (`FATURA_COM_PAGAMENTO`, `vinculo_multa_aberta.py:46`) → `_gz_desfazer_conferir` recusa (`vinculo_excecoes.py:185`). Não grava mais `multa_resolvida/perdoada` | `test_reaud3_desfazer_com_fatura_emitida_estorna_pela_nota_de_credito`, `test_reaud3_desfazer_com_multa_paga_recusa` |
| **5 · Q-C na tela** | "Isentar a multa (gestor) — motivo" só se `_gz_pode_isentar_multa(ator)` (`telas_saida.xml:108`); "Isentar e ver de novo" refaz a prévia (a isenção entra na versão); o termo da FR14 é gerado de novo com a isenção (`motor_balcao.py:92`). O motor continua a defesa (`familia_motor.py` `_acao_excluir_previa`) | `test_qc_isentar_a_multa_so_o_gestor_na_tela` |
| **REAUD-4** | o `novo_id` passa pelo escopo do ator ANTES de qualquer leitura (`familia_motor.py:352`, `_motor_autorizar(…, dados)`; recusa `nao_encontrado`). `check_company=True` no campo da janela NÃO foi posto: o assistente não tem `company_id`, e o Odoo 19 só registra aviso e pula a conferência (`odoo/orm/models.py:4049-4060`) | `test_reaud4_mudar_de_titular_nao_le_familia_de_outra_unidade` (prévia e efetivar; nenhum nome de lá no texto) |
| **REAUD-5** | quem isenta: `familia_motor.py:313` `_gz_pode_isentar_multa` (papéis do ator); `_gz_pode_isentar` (`vinculo_contrato.py:968`, cancelamento e adesão) chama. Multa resolvida depois: `vinculo_multa_aberta.py:199`/`:213` (`_gz_resolucoes_de_multa` + `_gz_resolvida_depois`), usadas na trava S2g e na readesão D5 | `test_reaud5_quem_isenta_e_a_regra_do_motor`, `test_reaud5_multa_resolvida_depois_tem_um_dono` |
| **REAUD-6** | só testes | `test_reaud6_a_chave_de_outra_acao_no_mesmo_vinculo_e_recusada` (M5'), `test_reaud6_o_sistema_nao_usa_o_prefixo_do_termo` (M11) |
| **Q-A** | o ciclo inteiro tem teste | `test_qa_ciclo_sair_com_multa_termo_assinar_desfazer_com_fatura_emitida` (sair com multa → termo → assinar → fatura emitida → desfazer → nota de crédito; S2g destrava) |

Testes: `gz_clinica/tests/test_f3_c3_reaud.py`, `gz_contratos_clinica/tests/test_f3_c3_termos.py`,
`gz_portal_recepcao/tests/test_f3_c3_balcao.py` (tag `gz_f3_c3`).

**Testes antigos ajustados (comportamento decidido):** `test_f3_e5_balcao` (a troca por pessoa:
`gz_motor_troca_ids`/`troca_ids`), `test_f3_canal.test_tirar_do_contrato_pela_janela_usa_o_motor`
(BUG-7: o plano do cenário ganhou o produto da taxa); `test_o4a_porta._termo_da_saida` (o clique
"Ver o que vai acontecer" — o "Tirar" continua em **7 cliques**, a meta),
`test_v_contratos.test_saida_tres_cartoes_e_dependente_vai_ao_gestor` e
`test_op_portas.test_saida_sem_pessoa_redireciona_e_com_pessoa_continua` (o passo 2 do "Tirar
dependente" começa pela prévia).

## 2. Provas

- **Vermelho no antigo:** worktree `/home/claude/wt/f3c3_prova_d64` (`d64637c` + só os 3 arquivos de
  teste): **18 testes, 7 falhas + 9 erros** (`/home/claude/logs/c3_verm_d64_1215_181816.log`). Os 2
  verdes são os do REAUD-6 (as guardas já existiam).
- **Mutantes** (`/home/claude/wt/f3c3_mut`, `a3940ff` + M5' `_gz_ler` sem conferir a ação + M11 o
  prefixo `termo:` liberado para o sistema): **2 testes, 2 falhas**
  (`/home/claude/logs/c3_mut_1215_182104.log`).
- **Alvo** (`gz_f3,gz_f3_e5,gz_f3_c3,gz_up_fr14`; `c3_alvo1_1215_181245.log`): 97 testes, 2 falhas —
  as duas de cenário (o `test_bug7` com uma asserção a mais, retirada; o ENG-2 sem o produto), ambas
  corrigidas no `a3940ff`.
- **Suíte dos 8 módulos e tours:** ver §4.

## 3. Fontes de verdade

| Regra | Dono |
|---|---|
| Multa de quem sai ("Tirar do contrato": prévia, termo, efeito) | `gz.clinica.familia._gz_multa_da_saida` → por pessoa `_gz_multa_propria_na_saida` |
| Quem sai em troca (quem é isento; pares da herança) | `gz.clinica.paciente.convenio._gz_pares_da_troca` |
| A troca que não se concretizou | `_gz_cobrar_multa_da_troca_desfeita` (chamada pela aprovação e pelo `_gz_encerrar` do pedido) |
| "Dá para faturar?" (produto da taxa) | `_gz_produto_da_taxa` (`_gz_faturar` e a recusa `multa_sem_produto`) |
| Quem isenta a multa | `gz.clinica.familia._gz_pode_isentar_multa` (`_gz_pode_isentar` e a tela chamam) |
| Multa resolvida pelo gestor depois | `_gz_resolucoes_de_multa` + `_gz_resolvida_depois` |
| Multas de uma saída / multa paga | `_gz_multas_da_saida` / `_gz_multa_paga_da_saida` |
| Escopo de quem pede (vínculo e o `novo_id`) | `gz.clinica.familia._motor_autorizar` → `_motor_no_escopo` |
| Dados do `excluir` no FR14 (prévia = salvar) | `gz.recepcao.saida._gz_dados_da_exclusao` |
| Texto da multa (prévia e termo) | `familia_frases.frase_multa` |

## 4. Números

- Verificadores (`a3940ff`): `lint.py --linha-de-base` **duplicação nova 0** (429 grupos, igual);
  versão × CHANGELOG sem problema nos 3 módulos; `verificar.py` só os 4 falsos positivos conhecidos;
  `detectar_colisoes.py` nenhuma perigosa; `auditar_odoo.py` os mesmos 4 achados (gz_conciliacao).
- Suíte dos 8 módulos sobre `a3940ff` (`/home/claude/logs/c3_suite_1215_182251.log`): **4120 testes,
  9 falhas + 11 erros**. 17 são da `linha_de_base_0512a_falhas.txt`; as 3 de fora eram testes do
  balcão que clicavam direto em "Salvar" no "Tirar dependente" (`TestO4aCliques.test_tirar_ate_7_cliques`,
  `TestVContratos.test_saida_tres_cartoes…`, `TestOpPortas.test_saida_sem_pessoa…`): ajustados em
  `d3457f8` e conferidos com o glossário e a C3 do balcão (`c3_ajuste_1215_201117.log`: **33 testes,
  0 falha**). A catraca `TestO4aGlossario` passou na suíte (já com o `b663708`). **Nenhuma falha nova.**
- Tours do balcão (SEM_PT=1, as tags dos `test_*_tours.py`; `c3_tours_1215_194052.log`): **475
  testes, 0 falha, 1 erro** — o `TestVContratos.test_saida_tres_cartoes…` acima, corrigido em
  `d3457f8`.

## 5. O que ficou aberto

1. A multa do "Tirar dependente" é calculada no dia em que o termo é gerado e de novo no dia da
   assinatura; no mesmo dia dão o mesmo valor (teste). Assinado dias depois, o valor pode mudar (um
   mês a menos; ou o fim dos 7 dias da entrada). É a "termo desatualizado" da decisão 16 — Q abaixo.
2. A troca com a exclusão assinada DEPOIS da aprovação do pedido: a isenção vale (a entrada já
   aconteceu), mas a herança S2e não roda (lacuna anterior, `editar.py` `action_aprovar`).
3. A troca desfeita num plano sem produto da taxa: a multa vira evento sem fatura (não dá para recusar
   um encerramento de pedido). Raro: a prévia já recusa a saída com multa sem produto.
4. No balcão só há usuários portal (`_gz_rc_eh_recepcao` exige `share`): hoje ninguém tem o papel
   "gestor" lá, e a opção "Isentar a multa" não aparece para ninguém. Q abaixo.
5. A nota de crédito do estorno não emite NFS-e de cancelamento: se a fatura da multa já teve nota
   fiscal, o cancelamento dela segue o caminho do financeiro.
6. Worktree de prova: `/home/claude/wt/f3c3_prova_d64` (pode sair; o dos mutantes já saiu).
7. A suíte inteira não foi repetida sobre `d3457f8` (só os testes tocados: `c3_ajuste`).

## 6. Decisões para o dono

**Q · O termo de exclusão assinado dias depois de gerado: vale a multa do termo ou a do dia da
assinatura?** Hoje o efeito recalcula na assinatura (o valor só cai com o tempo, exceto quando a
geração caiu nos 7 dias da entrada e a assinatura fora deles).
➡️ Recomendo: a data que vale é a do PEDIDO (a geração do termo), como no cancelamento
(`gz_rc_saida_pedido_em`): o efeito cobra a multa daquele dia.

**Q · "Isentar a multa" no balcão: quem é o gestor lá?** O balcão só tem usuários portal; o papel
"gestor" vem dos grupos internos.
➡️ Recomendo: oferecer a isenção na janela "Tirar do contrato" do backend (onde o gestor está), pelo
mesmo motor; no balcão, manter "Registrar para o gestor".

**Q · Troca com a exclusão assinada depois da aprovação do pedido.**
➡️ Recomendo: a herança S2e também no efeito do termo de exclusão quando o pedido já está concluído
(os mesmos pares de `_gz_pares_da_troca`).
