# Revisão independente — F3 (motor de família), commits 1cfdb63..0a16b03

Revisor: caça a bugs + engenharia. Worktree lido: `/home/claude/wt/rev_f3` (HEAD 0a16b03). Nada da
suíte foi alterado. Mutantes e reproduções numa cópia (`git archive 0a16b03`) em
`/tmp/claude-0/-home-claude/fe2aaada-4017-5b55-886f-99e1d7d717a6/scratchpad/mut`. Uma rodada só:
`rodar.sh <cópia> gz_contratos_clinica rev_f3_mut "gz_f3_canal,gz_f3_e3,gz_rev"` →
log `/home/claude/logs/rev_f3_mut_1215_145246.log`: **13 testes; 11 verdes COM os 3 mutantes; as 2
reproduções falham, ou seja, os dois defeitos existem.**
Não li os relatórios do implementador.

Veredito: **APTO COM RESSALVAS** (nenhum P0; 3 P1 latentes, que disparam no dia em que a versão do
termo com a cláusula do dependente (S9) for publicada, e 1 P1 de integridade, que já vale hoje).

---

### BUG-1 · P1 · A chave do termo é previsível e o canal pode escolhê-la: o termo assinado vira "executado" sem tirar ninguém
- **Onde:** `gz_contratos_clinica/models/motor_termo.py:115-116` (`chave="termo:%s:%s"`);
  `gz_clinica/models/familia_motor.py:207-211` (lê a chave antes de tudo, sem conferir ação nem
  vínculo); `familia_ato.py:42-51` (`_gz_ler` só pela chave); `gz_clinica/wizard/familia_janela.py:21-22`
  (`gz_chave` gravável, `readonly=False`, com `force_save` na view).
- **Evidência:** o teste de reprodução `test_rev_chave_do_termo_tomada_por_outra_acao` falha:
  `REV termo_b: executado dep B ativo: True`.
- **Reprodução:** a recepção gera o termo de exclusão de B (id T). Depois, em outra ação que dá
  certo (tirar A), manda `chave="termo:T:<id de B>"`. Quando B assina T, o motor acha a chave e
  devolve `repetido=True, ok=True`. B não sai, e o termo fica "executado".
- **Consequência:** um usuário interno, por RPC na janela, consegue anular o efeito de qualquer termo
  futuro, e o termo ainda aparece como cumprido. Pela mesma porta, `_gz_ler` devolve o resultado (com
  nomes e textos) de um ato de outra pessoa.
- **Correção (gz_clinica, motor):** a chave do canal só aceita `uuid4().hex`, e o prefixo `termo:`
  fica reservado ao `Ator.termo`. O `_gz_ler` confere que `acao` e `vinculo_id` gravados batem com a
  chamada; se não baterem, recusa.
- **Falso positivo?** Não. Exige um usuário interno agindo de má-fé (ou um script), mas a regra 9 do
  projeto pede integridade contra RPC.

### BUG-2 · P1 (latente: S9) · Saída por engano de dependente com multa própria não se desfaz, e a família fica sem poder incluir ninguém
- **Onde:** `vinculo_contrato.py:252-253` grava o evento `multa` DEPOIS do `exclusao`;
  `vinculo_excecoes.py:99-106` exige que a saída seja o último fato do vínculo; `gz_desfazer_saida`
  (`:145-171`) não cancela a fatura da multa; `vinculo_multa_aberta.py:121-127` faz a multa em
  aberto travar a inclusão (S2g).
- **Evidência:** `test_rev_desfazer_saida_com_multa_propria`: `REV ultimo evento do vinculo: multa`,
  depois `REV desfazer: A saída de … não é o último registro do contrato dele…`.
- **Reprodução:** dependente com a cláusula, 2 meses de contrato; `write({"ativo": False})` lança a
  multa; o gestor chama `gz_desfazer_saida` e recebe a recusa. "Incluir de novo" também é recusado
  (`cobranca_em_aberto`, coberto pelo próprio `test_s2_…`).
- **Consequência:** o Q50 ("Desfazer a saída") quebra para todo dependente com multa própria. A
  família fica presa até alguém cancelar a fatura à mão.
- **Correção (gz_clinica):** a regra "último fato" passa a ignorar o `multa` ligado à mesma saída. O
  desfazer cancela a fatura em rascunho dessa multa, ou grava `multa_resolvida`. Teste: o mesmo
  cenário, mais o desfazer e a inclusão em seguida.
- **Falso positivo?** Não. Hoje não acontece em produção só porque nenhuma versão do termo tem a
  marca `gz_multa_dependente`.

### BUG-3 · P1 (latente: S9) · Multa própria do dependente com três respostas: balcão, motor e efeito
- **Onde:**
  - Prévia do balcão ("Editar contrato"): `alteracao_contrato.py:496,500` traz `"multa": 0.0` fixo.
  - Prévia do motor (`familia_motor.py:550`): mostra `_gz_multa_propria`, sem as exceções.
  - Efeito (`vinculo_contrato.py:759-783`): cobra, exceto falecimento informado, janela de reajuste,
    isenção e `gz_troca_no_termo`.
- **Evidência:** `grep -rn _gz_multa_propria gz_portal_recepcao` não acha nada.
  `grep -rn gz_troca_no_termo .` só acha a LEITURA (`vinculo_contrato.py:769`); ninguém põe a marca.
- **Reprodução (leitura):** em "Editar contrato", "sai A, entra B" mostra multa 0. Ao assinar,
  `_gz_efeito_exclusao` → motor → `write(ativo=False)` cobra a multa de A. Isso também contraria a
  S2d/S2e (troca no mesmo termo não cobra). Na janela de reajuste, o motor mostra multa e o efeito
  não cobra.
- **Consequência:** o associado assina um valor e é cobrado de outro. É exatamente o "mesma prévia
  em todo canal" que o dono pediu.
- **Correção (gz_clinica dono):** uma função só, `_gz_multa_propria_na_saida(v, dia, contexto)`, com
  as exceções. A prévia do motor, a `_gz_previa_alteracao` e o efeito chamam essa função. O balcão
  (etapa C/E5) passa a pôr `gz_troca_no_termo` quando o mesmo termo tem saída e entrada. Até lá, a
  cláusula S9 não pode ser publicada.
- **Falso positivo?** A etapa C (balcão) ainda não foi feita, mas a regra S2 nasceu nesta obra já com
  dois donos.

### BUG-4 · P2 · O efeito do termo de inclusão agora falha onde antes executava (termos em voo)
- **Onde:** `motor_termo.py:106-108` manda todo termo `efeito == inclusao` para `efetivar("incluir")`;
  `familia_motor.py:171-175,374-381` exige titular ativo ou aguardando.
- **Evidência (leitura):** em `1cfdb63`, o `_gz_efeito_inclusao` só conferia o falecimento
  (`contrato_clinica.py`, diff). Agora, titular inativo resulta em `nao_se_aplica`, o efeito fica
  "falhou" e nasce uma tarefa.
- **Consequência:** termos de inclusão já enviados, cuja família foi transferida (separação) ou
  encerrada por um caminho que não cancela os termos abertos, passam a gerar tarefas falsas de
  "efeito pendente" depois do `-u`. O cancelamento normal cancela os termos abertos
  (`termos.py:652`), por isso a janela é pequena.
- **Correção (gz_contratos_clinica):** o termo de inclusão de titular já inativo apenas registra,
  como antes; ou consultar o pre-migrate e mostrar quantos termos assim existem em produção.
- **Falso positivo?** Possível, se não houver nenhum termo assim em produção. Precisa da consulta ao
  banco.

### BUG-5 · P3 · `Ator.termo` autoriza qualquer ação do catálogo, não só a do termo
- **Onde:** `motor_termo.py:128-142` (`_gz_motor_termo_autoriza` não compara `acao` com
  `_gz_motor_acao_do_termo`). O desenho §1.3 pede "`efeito == acao`".
- **Consequência:** um termo assinado e ainda não executado autoriza `cancelar` no titular
  (`"termo"` está nos papéis de `cancelar`). Só código do servidor constrói um `Ator`, então hoje é
  defesa em profundidade.
- **Correção:** passar a `acao` ao despacho e recusar quando divergir.

### BUG-6 · P3 · A multa própria escapa da trava S2g depois de uma transferência de titularidade
- **Onde:** `vinculo_multa_aberta.py:111-114` busca por `titular_id = titular` e não pela linhagem
  (`_gz_dominio_eventos_familia`, que trocas e quarentena já usam).
- **Consequência:** depois de transferir, a multa de dependente do titular antigo não trava a
  inclusão. Correção: usar o domínio da linhagem.

### BUG-7 · P3 · Sem produto de taxa no plano, a multa própria não vira cobrança e não trava nada
- **Onde:** `_gz_registrar_multa_propria` → `_gz_faturar` devolve False sem `produto_taxa_id`
  (`vinculo_contrato.py:1135-1137`). O evento `multa` fica sem fatura, e `_gz_fatura_em_aberto(False)`
  dá False.
- **Consequência:** a multa some em silêncio. O padrão já existia para o titular; aqui é regra nova.
  Correção: recusar a saída na prévia, ou criar a tarefa "configurar produto", quando houver multa
  sem produto.

---

## Testes que não protegem (prova por mutação, rodada acima)

Os três ficaram verdes com o mutante aplicado, ou seja, passariam com o defeito.

### ENG-1 · P2 · `test_dependente_que_mudou_de_familia_nao_sai_pelo_termo_velho` (gz_contratos_clinica)
- **Mutante M1:** `_gz_motor_termo_autoriza` devolve `v in termo.dependente_vinculo_ids`, sem
  conferir a família. O teste fica **verde**.
- **Por quê:** `gz_mudar_titular` cria uma linha nova e desliga a velha. O `alvos.filtered("ativo")`
  (`motor_termo.py:111`) descarta a velha antes de o motor conferir a família, então a conferência
  nunca é exercida. **Correção:** um cenário em que o MESMO vínculo continua ativo em outra família
  (`titular_id` regravado), ou chamar `efetivar` com `Ator.termo` direto.

### ENG-2 · P3 · `test_tirar_do_contrato_pela_janela_usa_o_motor` (gz_clinica, test_f3_canal)
- **Mutante M2:** a janela volta à prévia antiga (`previa = None` em `confirmar_acao_wizard.py:48`).
  O teste fica **verde**.
- **Por quê:** a frase do motor é a frase antiga (delegação), e o `gz_versao` vem do mixin,
  independente do texto. **Correção:** um cenário em que o motor acrescenta algo, por exemplo a
  frase da multa própria (S2), e afirmar essa frase na janela.

### ENG-3 · P3 · `test_janela_mostra_a_previa_do_motor` (gz_clinica, test_f3_canal)
- **Mutante M3:** `_compute_previa` volta a `gz_mudar_titular_previa`. O teste fica **verde**.
- **Por quê:** `previa["texto"]` do motor é `" · ".join([legado["texto"]])`, igual ao antigo.
  **Correção:** a mesma da ENG-2 (um caso em que a frase ou a recusa do motor difere da antiga, como
  `familia_ocupada` ou `contrato_mudou`).

Também conferi, e os testes protegem (o mutante de cabeça os derruba): `test_concorrencia_no_efeito_sobe`
(sem o `raise` de `contrato.py:903`, vira "falhou"), `test_termo_de_inclusao_reaplicado_faz_uma_vez`
(sem a chave, `repetido=False`), `test_decisao_2_readesao_…` (com a soma antiga, a inclusão é
travada), `test_decisao_4_…` (o `porque` muda).

---

## Regra com dois donos (item 1): resumo
| Regra | Donos que respondem diferente | Achado |
|---|---|---|
| Multa própria do dependente (S2/S2d/S8) | motor (prévia) × `_gz_previa_alteracao` (balcão: 0) × efeito do `write` | BUG-3 (P1 latente) |
| Cabe na família (limite) | `gz_previa_entrada` (só ativos) × `gz_clinica_adesao._gz_excede_limite` (com pendentes e conferência) × `editar._gz_excede_limite` | P3: já existia e está no plano (R3, E6); produção usa "ilimitado" |
| S2g (multa em aberto trava inclusão) | núcleo trava; site não avisa antes de assinar (`adesao.py:912-936` sem multa) | P3: o associado assina e a aprovação recusa (E6) |
| Q65 (CPF de quem assina a própria saída) | `previa("sair_proprio")` diz `pode=True`; a recusa só aparece no `efetivar` (`termos.py:538`, engolida em `termos.py:466` e reescrita em `motor_termo.py:165`) | P3 |

## Decisões do dono de 15/12 (item 2)
- **1. Taxa na troca:** OK. `_gz_incluir_dependente` cobra `taxa_inclusao_dependente` sempre (`vinculo_contrato.py:484-488`); teste `test_decisao_1_…`.
- **2. Multa de dependente trava só a inclusão; readesão pela D5:** OK no núcleo (`vinculo_multa_aberta.py:99-127,151-178`). A multa de contrato anterior vai ao gestor e não trava. Ver Q-B.
- **3. Fatura em rascunho no titular:** OK (`_gz_faturar`, `out_invoice` rascunho, `partner_id = titular`). Ressalva: BUG-7.
- **4. Só plano proporcional:** OK (`_gz_multa_propria`, `vinculo_contrato.py:820`; `fixa` sai cedo em `:736`).
- **5. Balcão sem sexo:** OK (`CAMPOS_DEPENDENTE` não mudou: `edicao.py:73`, `controllers/contrato.py:27`).
- **Fora das decisões:** S2d/S2e não estão ligados (BUG-3), e "vaga de substituição" continua em
  `gz_portal_recepcao/models/porta_unica.py:409`. É a etapa C, não feita; o relatório deve dizer isso.

## Migração e dados de produção (item 5)
- As colunas novas (`gz_clinica_vinculo_evento.canal`, `gz_contrato.gz_motor_acao/motivo`,
  `gz_contrato_modelo_versao.gz_multa_dependente`) e a tabela `gz_clinica_ato` nascem vazias:
  sem risco.
- Termos de exclusão em voo do balcão: `_gz_motor_acao_do_termo` (editar_r4 e porta_unica) leem as
  marcas antigas. A ordem do MRO confere: porta_unica é carregado depois e responde primeiro. OK.
- Termos de inclusão em voo: BUG-4.

## O que aguentou
- O motor DELEGA às donas atuais em vez de copiar (excluir, mudar_titular, cancelar, transferir,
  desfazer).
- A autorização vem antes do `sudo` nas três portas.
- "Não existe" e "não é seu" devolvem o mesmo dicionário.
- A recusa não prende a chave.
- O efeito roda em savepoint.
- A trava: advisory + `FOR NO KEY UPDATE` + toque em ordem de id, `lock_timeout` local desfeito no
  rollback do savepoint; o termo e o sistema relançam a concorrência; ODO-2 em `contrato.py:900-904`.
- Termo assinado duas vezes: o `_gz_aplicar_efeito` pula o "executado", e a reexecução usa a chave
  (exceto BUG-1).
- `@api.private` em `acoes/previa/efetivar/gz_multa_por_pessoa/_gz_multa_propria`.
- Os campos do motor no `gz.contrato` só se gravam em `sudo`.
- R1: `_gz_hoje_do_vinculo` em `gz_base.hoje`, e o assistente de cancelar usa o dia da unidade.
- `cpf_valido` unificado com a mesma conta.
- Cascata com `gz_cascata_familia` (S6, sem multa dupla).

## O que não julguei
- A suíte inteira dos 8 módulos (não rodei; usei uma vaga só) e os verificadores (`lint`,
  `auditar_odoo`, `verificar.py`).
- O banco de produção: quantos termos de inclusão em voo têm titular inativo (BUG-4).
- A concorrência real com duas conexões no efeito do termo (só li o caminho).
- A tela do balcão e do site (HttpCase).
- `test_f3_motor` além da leitura.

## Decisões para o dono
- **Q-A · Antes de publicar a versão do termo com a cláusula do dependente (S9):** os BUG-2 e BUG-3
  têm de estar corrigidos.
  ➡️ Recomendo: a S9 só vai à produção junto com a etapa C (balcão) e com o desfazer tratando a multa.
- **Q-B · "Mudar de titular" para uma família com multa de dependente em aberto:** hoje é recusado
  (passa por `_gz_incluir_dependente`). Conta como "inclusão" na decisão 2?
  ➡️ Recomendo: sim, trava (é uma entrada na família nova), com a frase dizendo de quem é a multa.
- **Q-C · Isenção da multa do dependente pelo gestor (S8):** não há caminho para isentar na saída
  (só no cancelamento, `MARCA_ISENCAO`).
  ➡️ Recomendo: a opção `isentar` no `excluir` do motor, só para o gestor, com motivo.
