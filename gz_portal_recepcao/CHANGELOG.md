# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.

## 19.0.6.44.1 — 2026-12-15 (obra ARQ, integração arq_integ1: F3 + limpeza 1)

PATCH. Sem migração. Integra o ramo `arq_limpeza1` (cece261) sobre a F3 (`arq_f3_motor`, d3457f8).
O trabalho da limpeza foi numerado 19.0.6.41.1 no ramo dela, número que a F2 também usou e que nunca
foi publicado; aqui ele entra uma vez só, nesta versão, acima de 19.0.6.44.0 (F3) e de 19.0.6.41.1 (limpeza 1).

- Limpeza: remove `gz.recepcao.familia._gz_janela_transferir`, `gz.recepcao.familia._gz_transferir_preparar`, a função `proibidos_em` (porta_unica.py) sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).
- Nenhuma regra da F3 muda: as funções removidas não têm chamador também no código da F3
  (conferido por nome, palavra inteira, depois do merge).

## 19.0.6.44.0 — 2026-12-15 (obra ARQ, F3 etapa 3b, C3: a reauditoria)

MINOR.

- REAUD-1: o "Tirar dependente" (FR14) ganha o passo "Ver o que vai acontecer" — a prévia do motor
  (a multa de quem sai, a mensalidade), com a versão que o "Salvar" devolve ao `efetivar`
  (`_gz_previa_exclusao`, `_gz_dados_da_exclusao`); saiu a frase "Na exclusão de dependente não
  há multa" e o R$ 0,00 fixo do termo.
- Q-C na tela: "Isentar a multa" (com motivo) só para quem o motor deixa isentar
  (`_gz_pode_isentar_multa`); o termo da FR14 é gerado de novo com a isenção.
- REAUD-2: o "Editar contrato" marca no termo de exclusão só quem sai em par
  (`gz_motor_troca_ids`, a regra do núcleo); na aprovação, quem saiu em par sem entrada aprovada
  paga a multa; o pedido recusado ou encerrado (`_gz_encerrar`) cobra a multa de quem saiu em par.

## 19.0.6.43.1 — 2026-12-15 (obra ARQ, F3 etapa 3, C2: correção)

PATCH. A herança S2e na aprovação saiu do `action_aprovar` (público) para `_gz_rc_herdar_da_troca`
(privado): a varredura RPC (`test_r1_rpc_portal`) não aceita `sudo` em método público.

## 19.0.6.43.0 — 2026-12-15 (obra ARQ, F3 etapa 3, C2)

MINOR. A chave do motor do balcão no formato da prévia (BUG-1); a revisão do "Editar contrato"
mostra a multa própria de quem sai, pela regra única do núcleo (BUG-3).

## 19.0.6.42.0 — 2026-12-15 (obra ARQ, F3 etapa 3: E5, o balcão pelo motor)

MINOR (telas com o campo oculto da versão do motor; sem migração).

- `models/motor_balcao.py`: o papel do balcão conferido no banco (`_gz_ator_papeis`), o termo de
  saída aberto (`_gz_motor_termo_aberto`), o termo da FR14 e o pedido do "Editar contrato" pelo
  gancho `_gz_motor_gerar_termo` (R1: o incluir do motor nasce deste pedido).
- "Sair do convênio", "Virar titular" e "Mudar de titular": a janela é a prévia do motor (frases,
  recusa, versão) e a confirmação é `efetivar`; o balcão só coleta (o "conferi", o CPF de quem
  assina, Q65).
- "Tirar dependente" (FR14) pelo motor, vários no mesmo termo; "Editar contrato" pelo motor
  (`alterar`), com a troca no mesmo termo marcada (S2d) e a herança na aprovação (S2e).
- O termo de cancelamento assinado cancela pelo motor (R3).
- Sai "vaga de substituição" das telas, do JS e das mensagens: a palavra é "troca".

## 19.0.6.41.3 — 2026-12-15 (obra ARQ, F3 etapa 2: E3)

PATCH (sem mudança na tela).

- O efeito dos termos de exclusão da área (o titular tira, Q49 "assinado por ele", Q56 "virar
  titular") é feito pelo motor de família, pela ponte dos termos (`gz_contratos_clinica`): saiu a
  gravação própria de `editar_r4._gz_efeito_exclusao` e de `porta_unica._gz_efeito_exclusao`;
  ficam o lembrete da cooperativa e o resultado que a área mostra. As marcas da área dizem ao
  motor a ação (`_gz_motor_acao_do_termo`, também para os termos em voo).

## 19.0.6.41.2 — 2026-12-15 (obra ARQ, F3)

PATCH (sem efeito externo).

- As cópias de `TEXTO_MUDOU_CONTRATO` (`editar.py`) e da recusa "Esta pessoa não está entre os seus
  dependentes." (`portal_exclusao.py`) saíram: os textos são os do núcleo (`familia_frases`).

## 19.0.6.41.1 — 2026-12-15 (obra ARQ, F2: a fábrica única dos dados de teste)

PATCH (só testes; sem migração).

- Os testes importam `NASCIMENTO_ADULTO` e o gerador de CPF da fábrica do `gz_clinica` (antes:
  `gz_contratos_clinica/tests/adulto.py` e o `_cpf` de `test_conferencia`/`test_portal_agendar`).
- `test_0512_correcao1` (Q53, remessa da outra unidade) e `test_0512_integ` (`_fazer_menor`) montam
  pela fábrica; o `_cpf_b` saiu.

## 19.0.6.41.0 — 2026-12-05 (obra 0512, correção 2: reauditoria 0512a — RA-1, Q65, RA-10)

MINOR. Sem migração (template novo `saida_do_proprio_cpf`, criado no `-u`).

- RA-1 (ARQ-Q60): a "Saída" (FR14) e o "Editar contrato" mostram a recusa PRONTA do núcleo (`_gz_recusa_saida`) sem moldura própria, e o salvar da saída levanta a mesma frase. Saiu o repasse `gz.recepcao.editar._gz_bloqueio_exclusao`.
- Q65: "Sair do convênio (assinado por ele)" e "Virar titular" — sem CPF no cadastro do dependente, a janela pede o CPF e a foto do documento e grava pelo "Completar CPF" (`_gz_gravar_cpf`, a mesma regra da tela "Completar CPF", agora uma função só) antes de gerar o termo; CPF incompleto ou errado: recusa e aponta o Editar contrato.
- RA-10: o aviso "Desfazer a saída" do Editar contrato vem da chave própria da prévia do núcleo (`desfazer_saida`), não de todos os `avisos`.
- Testes: `test_0512_correcao2.py` (etiqueta `gz_0512_corr2`); `test_r4_editar`, `test_r4_seguranca` e `test_o3_um_lugar_so` ajustados ao texto único e à saída do repasse.

## 19.0.6.40.0 — 2026-12-05 (obra 0512, correção 1: canais com a mesma regra)

MINOR. Sem migração.

- Q57: `_gz_pedir_saida_por_termo` (o "Tirar do contrato" do backend) usa o MESMO termo de exclusão do balcão (`_gz_criar_do_titular`); a saída vale na assinatura.
- Q60: as recusas da saída barrada do balcão e do portal (Editar, termo, Sair do convênio, Virar titular, pedido pelo portal) usam a do núcleo (`_gz_recusa_saida`); saíram a constante repetida `TEXTO_EXCLUSAO_GESTOR` e o `_gz_bloqueio` da porta.
- Q59: a exigência do termo assinado saiu do `_gz_aprovar` (agora é da aprovação, no autoatendimento).
- Testes: `test_0512_correcao1.py` (Q57, Q60) e a fotografia O3 com o texto único.

## 19.0.6.39.0 — 2026-12-05 (obra 0512, correção 1, ajuste 2)

MINOR. Sem migração.

- REV-1: o "O que fazer agora" do Meu dia mostra as divergências ABERTAS da remessa da unidade da recepcionista ("a cooperativa cancelou e ainda está ativo"), com o link da família e o "Marcar resolvida" (rota `POST /recepcao/contratos/remessa/<id>/resolvida`, pela porta da unidade; a de outra unidade é o 404 neutro). A gravação é a do núcleo (`_gz_marcar_resolvida`). Ato novo no registro da área: `resolveu_divergencia`.
- Q54 (uma fonte só): a folha de assinatura da saída pedida pelo próprio dependente não repete mais o "peço a minha saída" — o texto é o do termo (`modelo_termo_exclusao_pelo_proprio`), impresso junto com a folha; a folha diz quem assina. `_gz_rc_saida_assinante` devolve, no 4º item, se quem assina é o dependente.
- Testes: `test_0512_correcao1.py` (divergência no balcão, isolamento por unidade; a folha sem a declaração repetida) e `test_0512_integ.py` (a declaração lida do texto do termo).

## 19.0.6.38.0 — 2026-12-05 (obra 0512, correção 1 da revisão independente)

MINOR. Sem migração.

- REV-2/Q50: a revisão do "Editar contrato" (Incluir dependente) mostra, para quem volta e saiu por engano, a frase do núcleo do "Desfazer a saída" e o link "Registrar para o gestor: Saída por engano".
- Q56: "Virar titular" — a saída é assinada pelo PRÓPRIO dependente, pelo mesmo caminho do "Sair do convênio (assinado por ele)" (`_gz_termo_do_dependente`); a folha, a conferência de adulto e a página do termo valem para os dois.
- Q53: "Mudar de titular" — o termo da família nova nasce sempre (o núcleo o garante); o teste da tela passou a exigi-lo.
- Testes: `tests/test_0512_correcao1.py` (etiqueta `gz_0512_corr1`); `test_o4a_porta.py` (Virar titular e Mudar de titular).
- `test_o3_fotografia`: os casos `quarentena_c13` e `quarentena_zero_nao_espera` passam a ter a frase do "Desfazer a saída" (mudança de propósito, REV-2).

## 19.0.6.37.0 — 2026-12-05 (obra 0512 "família e contrato", integração + balcão parte 2)

MINOR. Sem migração (campo novo `gz.contrato.gz_rc_pelo_proprio`, criado no `-u`; nenhum registro de dados sai).

- Q49/Q49a: "Sair do convênio (assinado por ele)" na linha do dependente ADULTO da família (`/familia/<t>/sair_proprio/<dependente>`): "O que vai acontecer" (sai da família, o contrato do titular continua; quem assina é ele, no papel; sem multa e sem gastar vaga; o titular é avisado; a mensalidade nova), "Conferi o documento com foto" e o termo de exclusão da FR14 em que o CONTRATANTE é o próprio dependente (a marca do servidor `gz_saida_assina_dependente`, `gz_contratos_clinica`). A página do termo e a folha de assinatura falam de quem assina ("Dependente que pede a própria saída", com a declaração dele). Anexado o papel, a saída é a do núcleo (`gz_sair_pelo_proprio`: evento de exclusão sem gastar vaga, titular avisado, sem gestor, sem UC dele, sem multa); antes de o papel virar prova, a regra de adulto é conferida de novo. Menor ou sem data de nascimento: a recusa do núcleo, na tela.
- O9 (08/11) sai: o CPF de um dependente na busca da saída não leva mais ao "Registrar para o gestor" como "separacao" — diz para digitar o CPF do titular e, se a pessoa é adulta, aponta "Sair do convênio (assinado por ele)" (`sair_url`); a dica do "Editar contrato" e a da janela do gestor foram reescritas. A chave D4a (`gz_saida_dependente_pelo_proprio`) sai do "Virar titular" (a frase e o botão "registre para o gestor") e do efeito do termo.
- Q47: a regra de adulto do balcão é a do núcleo (`_gz_e_adulto`/`_gz_exigir_titular_adulto`): "Virar titular" e a pessoa livre usam a mesma conta, e a recusa mostra o texto do núcleo. Sem dependente adulto, o cartão "Transferir titularidade: óbito" e o aviso do titular falecido apontam "Cancelar por falecimento (sem multa)".
- Q50: a janela "Registrar para o gestor" mostra o prazo de CADA motivo (1 dia útil na "Saída por engano"; 2 nos outros) e, com o motivo já escolhido, a data dele — antes era uma data só, sempre de 2 dias úteis.
- Q48: sai o aviso da idade de cada dependente no checklist da conferência (CLI-8, `_gz_avisos_idade`): o checklist é sempre o fixo. `_gz_inativo_desde` continua contando um `saida_idade` antigo (é histórico, não a regra).
- Testes: `tests/test_0512_integ.py` (etiqueta `gz_0512_integ`); `test_o4a_porta`, `test_0811_familia`, `test_v_contratos` e `test_lote_a3_1211` (CLI-8) passaram a provar a regra nova. Os dados de teste ganham data de nascimento adulta relativa a hoje (`gz_contratos_clinica/tests/adulto.py`).

## 19.0.6.36.0 — 2026-12-05 (obra 0512 "família e contrato", balcão parte 1)

MINOR. Sem migração (nenhum registro de dados sai: a rota do registro do gestor e o cartão eram código).

- Q44: "Mudar de titular" volta para a recepção, como antes do 0811z10 (desfaz a F3.4): a ação na linha de cada dependente ativo abre a tela com o CPF do novo titular, a prévia do núcleo ("O que vai acontecer") e, com "Conferi o documento", conclui pela regra do núcleo. O termo de inclusão da família nova vai para o novo titular assinar (a mensagem de pronto diz isso quando o termo nasce). Saem o cartão "Mudar de titular" do bloco "Com o gestor" e a rota `/familia/<t>/mudar_titular` que abria o registro para o gestor. Óbito e separação pelo registro (F2.4) continuam.
- Concluídos: a exclusão assinada que o gestor desfez depois ("Desfazer a saída") aparece como "Exclusão assinada pelo titular — saída desfeita em dd/mm" (com "(1 de 2 pessoas)" quando só parte voltou); a situação vira "Saída desfeita" / "Saída desfeita em parte". Vale também no "Contrato de dependentes".
- Relatório de cancelamento à cooperativa: a coluna "Pessoas no contrato" traz a contagem e os nomes de quem caiu junto, o titular primeiro ("3 pessoas: Jair …, Lia …, Davi …"), na tela, no PDF e no pacote.
- A "Idade máxima do plano" sai do relatório de exclusão (a idade máxima do dependente sai do sistema); um evento antigo de saída por idade não derruba o relatório.

## 19.0.6.35.0 — 2026-11-28 (obra 2811 "simplificar sem perder"; pacote 0811z10)

MINOR.
Migrações em `migrations/19.0.6.35.0/`: `pre-bloco_papel.py` (apaga as views `saida_termo_o4b` e `contrato_acompanhar_o4b`, substituídas pelo bloco único), `post-tipo_gestor.py` (as tarefas abertas que o balcão agenda passam ao tipo "Gestão de contratos").

- F2.1: as tarefas do gestor que o balcão agenda (multa do cancelamento, desistência/pedido de cancelamento, papéis da semana, "Não fui eu", aditivo) nascem no tipo "Gestão de contratos". Prazo padrão: 2 dias.
- F2.4: na ficha da família, "Transferir titularidade: óbito" e "…: separação" abrem o "Registrar para o gestor" com o motivo marcado; a tela /familia/<t>/transferir redireciona para o registro.
- F3.3: "Imprimir e anexar o termo assinado" é um bloco só (`bloco_papel`), com o código da folha dentro.
- F3.4: "Mudar de titular" sai da linha de cada dependente e vira cartão do gestor; a rota antiga redireciona.
- F3.5: sai da ficha o cartão "Com o gestor" que estava escondido por CSS.
- Q9: a busca do topo e "Alterar dependentes ou editar contrato" por CPF ou UC que acham uma família só vão direto à ficha; por nome, a lista.
- F4.1: Definições › Contratos, bloco do balcão: à mostra só a "Assinatura eletrônica nos termos de exclusão e cancelamento"; o resto no modo desenvolvedor (valores mantidos).
- F4.2: as dicas do rodapé, menos a do "Para conferir", são fixas da suíte; o texto gravado é ignorado (log).
- F4.3: as chaves dormentes "saída eletrônica" e D8 têm data de decisão 28/12/2026, com teste de guarda.
- F5.4/F5.5: "pedidos do site" no lugar de "autoatendimento"; "Aprovar parado" vira "Aprovar travado"; listas vazias explicam o seletor de empresas.
- Testes: a R4 confere a rotina semanal pelo horário agendado (segunda, 10:00 UTC).

## 19.0.6.34.0 — 2026-11-25 (padronização das portas do balcão)

MINOR. Pedido do dono (25/11): um só destino para "Editar contrato" (a ficha com "O que a pessoa quer fazer?"), uma só busca.

- **Todo "Editar contrato" leva à ficha da família** ("O que a pessoa quer fazer?"), por uma fonte
  única: `gz.recepcao.editar._gz_url_porta(vinculo, unidade)`. Vale na busca do topo, nos
  Concluídos, na tela Ligar (pedido e retenção), no "Alterar dependentes ou editar contrato" e no
  "Contrato de dependentes". Do dependente, a família do titular com a linha dele em destaque; do
  titular cancelado, a ficha também (lá só "Voltar a ser associado"). O pedido em andamento continua
  com "Abrir pedido" / "Corrigir". O formulário `/editar/<id>` fica como destino dos cartões; sem
  recorte, o título passa de "Contrato de dependentes" a "Editar contrato".
- **Busca do topo:** "Editar contrato" em destaque (botão cheio), "Atualizar contato" secundário (o
  endereço vem pronto do servidor, `r["contato"]`); o link "Ver a família" saiu (era o mesmo destino).
  O resultado virou um template (`busca_resultados`) e mostra as iniciais no avatar.
- **Menu:** "Tirar dependente ou cancelar" passa a se chamar **"Alterar dependentes ou editar
  contrato"** (`/recepcao/contratos/alterar`): a MESMA busca (`_gz_buscar`) e o MESMO resultado da
  busca do topo, mais as listas dos termos de saída da unidade ("Esperando o papel assinado", "Avise a
  cooperativa"), que estavam na tela da saída. O `/saida` sem pessoa redireciona para lá (com o aviso);
  com a pessoa (os cartões da ficha, por POST) continua igual; `?tipo=` abre a escolha (o cartão do
  cadastro antigo sem CPF válido).
- **"Contrato de dependentes" fica, como busca de CONTRATOS:** a mesma busca, e o resultado em linhas
  iguais às dos "Concluídos" (template `linha_concluido`, função `_gz_linha_resolvidos`): titular com
  número do contrato e tipo; CPF, UC e o WhatsApp; resultado; situação do contrato hoje; Editar
  contrato (→ ficha), Baixar e Notas. Não abre mais direto o Editar pelo CPF. Sem pedido aprovado na
  janela dos Concluídos, a linha sai do termo assinado mais recente, com o "Baixar" da ficha e sem
  "Notas" (`models/op_portas.py`).
- Textos que citavam o menu antigo ("Tirar dependente ou cancelar") passam ao nome novo; os links
  "voltar" que iam ao `/saida` vão ao `/alterar`.

## 19.0.6.33.0 — 2026-11-25 (ondas 2 a 5 do ciclo do contrato; pacote único com a onda 1)

MINOR.
Migração `migrations/19.0.6.33.0/post-o4b_fluxos.py` (os termos impressos antes desta versão continuam aceitos sem o código da folha).

### Onda 2 · O2A — cancelar o titular fecha tudo o que estava aberto (C7/BUG-04, D3, S2)

- **Termo de saída por assinar.** O cancelamento do titular por qualquer caminho encerra o termo de saída
  da Gestão de Contratos que ainda espera assinatura (por exemplo, uma exclusão de dependente esperando o
  papel). O termo fica "Cancelado", e o resultado registra "Encerrado sem efeito: contrato cancelado …".
- **Tela "Cancelar o convênio" (D3).**
  - Lista as consultas marcadas de quem perde o convênio, em todas as unidades, cada uma com a caixa
    "Desmarcar". O padrão é manter como particular.
  - A escolha é gravada no termo (`gz_rc_saida_desmarcar`) e vale na assinatura.
  - A tela também mostra o que será encerrado.

### Onda 2 · O2B — transferência de titularidade inteira (C5, D7, S6)

- **"Transferir titularidade" na ficha da família** (`/recepcao/contratos/familia/<id>/transferir`): a
  recepção escolhe o novo titular, o motivo (óbito ou separação — "outro" só o gestor, no Odoo), anexa a
  certidão/declaração e o termo assinado pelo novo, e "Envia ao gestor" (o pedido "a conferir" do núcleo).
  Nada muda no contrato até o gestor concluir. Sem JS, CSP estrita, código de ato, 404 neutro.
- Os 7 dias da desistência (`_gz_assinatura`, `_gz_janela_desistencia`) não reabrem para quem recebeu a
  família por transferência (conta o início do contrato da família) — o balcão não cancelava sem multa.

### Onda 2 · O2D — readesão com um rótulo só (C8), multa antiga sem bloquear (D5 revista), quarentena na prévia (C13)

- D5: a multa "A conferir pelo gestor" do termo de cancelamento do balcão (V4) passa a contar como
  multa em aberto na readesão (`models/multa_aberta.py`, gancho `_gz_multas_a_conferir`).
- C13: a prévia e a gravação do "Editar contrato" conferem a quarentena de quem entra e já tem
  cadastro pelo CPF (`_gz_novos_com_cadastro`). A ficha "Para conferir" mostra a frase da situação
  `quarentena`.

### Onda 2 · O2E — portal: tirar dependente vira pedido com termo (C9), exclusão a distância desligada (D8)

- **C9:** o pedido do portal vira o MESMO termo de exclusão da "Exclusão ou cancelamento" (FR14):
  `gz_rc_saida = "exclusao"`, na unidade do convênio, na lista "Esperando o papel assinado", com
  as travas do balcão (um termo aberto por titular, dependente com multa/permanência própria fica
  com a recepção). O dependente sai na assinatura e a área mostra o lembrete "avise a cooperativa".
  Campo novo `gz.contrato.gz_rc_saida_portal` (só o servidor grava). Unidade sem a Gestão de
  Contratos ligada: fica a solicitação do `gz_clinica`.
- **D8:** chave nova por UNIDADE `res.company.gz_rc_portal_exclusao_eletronica` (Definições ›
  Gestão de Contratos, "Tirar dependente pelo portal: assinatura no celular (depende de parecer
  jurídico)"), DESLIGADA nas cinco. Ligada: o termo pedido no portal vai ao titular pelo link de
  assinatura (gz_sign) e ele assina a distância. Cada mudança vai ao registro da área
  (`mudou_portal_exclusao_eletronica`). O cancelamento do titular continua presencial (a chave
  global da FR14 não muda).

### Onda 3 · T1-A — o núcleo da alteração do contrato (classificador e prévia únicos)

- Teste `test_fr15.py` (`test_previa_conta_quem_sai_no_limite`): compara só `erro` e `trocas` da
  `gz_previa_entrada` (a prévia ganhou chaves no núcleo).

### Onda 3 · T1-C — adaptador do balcão e a fotografia

- Editar contrato: adaptador do núcleo, SEM uso por tela nenhuma neste tempo (nada muda para a recepção).
  - `_gz_mudancas_do_form(...)`: o formulário vira o dicionário `mudancas` do núcleo (§2 do PLANO_O3), com a
    validação de hoje e na mesma ordem; por dependente, a troca × correção e o CPF novo vêm do `gz_clinica`
    (`_gz_conferir_correcao_dependente`, `_gz_conferir_cpf_novo`), com os nomes das frases de hoje.
  - `_gz_previa_via_nucleo(...)`: o mesmo dicionário de `_gz_previa`, a partir de `_gz_previa_alteracao`
    (recusa, limite/trocas/quarentena, plano, custo); o balcão só formata.
  - `_gz_ler` ganhou o parâmetro opcional `conferir` (o caminho antigo não muda).
- Teste novo `test_o3_fotografia.py` (tag `gz_o3c`): 44 formulários — `_gz_previa` == `_gz_previa_via_nucleo`
  == `tests/data/o3_fotografia.json` (gerado do código de hoje e conferido à mão; datas do dia como `<data>`).

### Onda 3 · T2 — o balcão chama o núcleo

- Editar contrato passa a perguntar ao NÚCLEO (`gz_clinica`), sem mudança visível para a recepção:
  - a revisão (`_gz_previa`) é a prévia do núcleo (`_gz_previa_via_nucleo` → `_gz_previa_alteracao`);
  - a gravação (`_gz_montar`) executa o `plano` de `vinculo._gz_aplicar_alteracao(mudancas)` (trava a
    família, refaz a prévia: limite, trocas, quarentena): aditivo → termo aditivo, excluir → termo de
    exclusão, incluir → inclusão;
  - saíram do balcão: `_gz_ler`, `_normal`, a regra "dois documentos = outra pessoa", a do CPF novo, a
    conta do `gz_previa_entrada`, `_gz_o_que_vai_acontecer`, `_gz_novos_validos`;
  - `_gz_bloqueio_exclusao` e `_gz_novos_com_cadastro` delegam ao núcleo;
  - a confirmação leva a versão da FAMÍLIA (`versao_familia`, campo oculto novo em `editar_confirmar`)
    além da do formulário; qualquer uma diferente → "O contrato mudou desde que você abriu esta página".
  - o motivo da exclusão vai ao núcleo como CHAVE (`MOTIVOS_SAIDA`); o termo escreve o rótulo.
- Testes: `test_o3_fotografia` (44/44 iguais ao JSON do T1), `test_o3_um_lugar_so` (novo; tag `gz_o3t2`).

### Onda 3 · T3a — dado básico sem termo, com registro (D2)

- **Editar contrato só com dado livre**: a revisão mostra "Muda agora, sem termo" e um botão
  "Salvar os dados" (sem "Como o titular vai assinar?"); salvar grava na hora, sem pedido, sem
  termo e sem mensagem, e volta à ficha da família com "Dados atualizados, sem termo". O registro
  de acessos fica `editou_contrato` com o detalhe "dado livre" (a Auditoria mostra "Editar
  contrato: dado livre").
- **Misto** (dado livre + correção, UC, inclusão ou exclusão): o livre vale ao salvar; o resto
  vai para a assinatura como antes, e o aditivo (dados, rótulos, anexo "antes → depois" e a
  mensagem ao titular) não leva mais as linhas livres. O registro: "aditivo + dado livre". Se algo
  falhar depois (sem celular, foto da conta…), nada fica gravado pela metade.
- Só dado livre com um aditivo de antes ainda em assinatura: "Resolva esse pedido antes" (o
  aditivo gravaria por cima ao ser assinado). Outros pedidos em andamento não barram.
- Prévia do Editar: a chave `sem_termo` (só quando há) e o `resumo_aditivo` sem as linhas livres.
- Fotografia (`test_o3_fotografia`) refeita só nos 5 casos que mudam de propósito, mais 3 casos
  novos de grafia; cada um com teste próprio (`test_o3t3a_d2`).

### Onda 4 · O4A — porta única no balcão (7 cartões) e glossário único

#### Novo — a porta única na ficha da família (onda 4, plano §5 item 4)
- **"O que a pessoa quer fazer?"** na ficha da família: os cartões Atualizar dados · Incluir dependente ·
  Tirar dependente · Pôr outra pessoa no lugar · Trocar a conta de luz · Cancelar o contrato (titular ativo);
  só **Voltar a ser associado** (titular cancelado); nenhum em conferência ou titular falecido. "Com o
  gestor": **Transferir titularidade** (O2B) e **Trocar de cooperativa** (registro "a conferir" do gestor;
  quem troca é o gestor, no Odoo — O5B). O servidor decide quais valem (`models/porta_unica.py`,
  `gz.recepcao.familia._gz_cartoes`); os outros somem.
- **Cada dependente com as ações dele** na linha da ficha: Tirar dependente (o termo da FR14 já com a pessoa
  marcada e o CPF do titular por POST), **Mudar de titular** (a regra do núcleo, S8: prévia, "Sim,
  prosseguir"/"Não") e, adulto, **Virar titular**.
- **Virar titular** (`/familia/<t>/virar_titular/<d>`): "O que vai acontecer" calculado no servidor (não
  gasta vaga de substituição, o prazo para uso do desconto continua até 30 dias, mensalidade de/para); gera o
  termo de exclusão que o TITULAR assina (o papel da FR14), marcado só pelo servidor
  (`gz.contrato.gz_rc_para_ser_titular`); anexado o papel, a saída é a do núcleo (`gz_sair_para_ser_titular`,
  O2C D4b/D4c) e aparece o "Abrir um Contrato novo" de sempre. D4(a) ligada: a tela manda ao gestor.
- **Pessoa "sem titular"** (O2A) buscada: a ficha mostra a situação e os cartões "Entrar como dependente de
  outro titular" e, adulta, "Virar titular" (o Contrato novo já preenchido: `/contrato/novo?livre=<vínculo>`,
  nome, CPF e nascimento; nunca o contato).
- **O "Editar contrato" recortado pela intenção** (`?intencao=dados|incluir|trocar|conta_luz`): a mesma tela;
  o servidor diz o que fica aberto (`gz.recepcao.editar._gz_recorte`), o resto recolhido até "Mostrar o resto
  do contrato" (CSS `:has()`, sem JS); nunca recolhe campo obrigatório vazio nem o que já foi mexido. Incluir
  já abre o primeiro bloco. O "Voltar" leva à ficha.
- Cancelar e Voltar a ser associado usam as rotas da O4B quando existem (`_gz_o4b_cartoes`); senão, as de
  hoje (a FR14 pelo CPF, por POST; o Contrato novo).

#### Mudou — glossário único (plano §5 item 5; parecer 04 §6)
- "Excluir este dependente"/"Excluir um dependente"/"Sai do contrato" → **Tirar dependente**; "Trocar por
  outra pessoa" → **Pôr outra pessoa no lugar**; "Troca de UC" → **Trocar a conta de luz**; "Conta como N
  troca(s)" → **"Usa N vaga(s) de substituição · vagas de substituição: restam M"**; "Só registrar o pedido"
  → **Anotar pedido de cancelamento**; o menu e a tela "Exclusão ou cancelamento" → **Tirar dependente ou
  cancelar**; "é uma readesão" → "está voltando a ser associado". Teste-catraca (`test_o4a_porta`) falha se
  um termo proibido voltar aos templates, ao JS ou às telas renderizadas.
- **Vermelho só na recusa** (UX-7): o botão "Tirar dependente" e o selo de quem vai sair (Editar), o ícone
  do "Cancelar o contrato" (saída) e o "Registrar desistência" (andamento) deixaram o vermelho.
- Arquivos novos: `models/porta_unica.py`, `controllers/porta_unica.py`, `views/porta_unica.xml` (no
  manifesto, sem mudar a versão), CSS em `telas_familia.css`.

### Onda 4 · O4B — Voltar a ser associado pelo CPF, Cancelar a partir da pessoa, código da folha (C6)

- **Voltar a ser associado** (onda 4, UX-6, D5 revista): `GET|POST /recepcao/contratos/voltar` (pelo CPF) e
  `GET|POST /recepcao/contratos/familia/<titular>/voltar` (da ficha do titular encerrado). O cadastro é achado
  também ARQUIVADO; o formulário vem preenchido (identidade e celular do cadastro; endereço, UC e convênio do
  último contrato); "O que vai acontecer" (contrato novo, prazos e permanência recomeçam, plano de hoje); a multa
  do contrato anterior em aberto só INFORMA (a volta segue; o gestor trata na fila "a conferir"); os dependentes
  do contrato anterior vêm para marcar quem volta junto (cada um como inclusão, sem quarentena) e há lugar para
  incluir gente nova. Envia pelo "Contrato novo" de sempre; a aprovação cria a linha nova "Readesão".
- **Cancelar o contrato a partir da pessoa**: `GET /recepcao/contratos/familia/<titular>/cancelar` abre a tela da
  saída já no cancelamento deste titular (sem menu, cartão e CPF), com "O que vai acontecer" (quem sai junto,
  multa ou o motivo de não ter, consultas marcadas, o que fica encerrado, o lembrete da cooperativa) e o botão
  "Cancelar o contrato de NOME e de mais N pessoa(s)".
- **C6/SEG-1 — prova do papel com código**: a folha de assinatura impressa (termos de exclusão/cancelamento e os
  termos do pedido em papel — FR9, Plano B, Editar contrato) traz um código de 8 letras e números e um QR (número
  do termo + código). Ao anexar o papel, a recepção digita o código; errado, vazio ou termo nunca impresso pelo
  sistema = recusa com o caminho certo (registrada, com teto por hora); certo = a saída na hora. Folha impressa
  antes da atualização: aceita "sem código". Campos novos no termo (`gz_rc_papel_codigo`, `_estado`,
  `_conferido_por_id`, `_conferido_em`), só o servidor grava.
- **Conferência semanal do gestor**: rotina diária que, uma vez por semana por unidade, cria a tarefa "Conferir os
  papéis anexados nesta semana (N)" para os responsáveis, com a lista; menu "Gestão de Contratos: papéis anexados"
  (Pendências do gestor) e o botão "Conferi o papel" no termo.
- Vermelho só na recusa: o ícone do cartão "Cancelar o contrato" e o "Descartar este termo" deixam o vermelho.
- Ficha da família: botões "Voltar a ser associado" / "Cancelar o contrato" (herdado `familia_o4b`; sai quando os
  cartões da O4A entrarem).
- Migração `migrations/19.0.6.33.0/post-o4b_fluxos.py`: grava `gz_portal_recepcao.papel_codigo_desde` (idempotente).

### Integração

- Integração: o relatório de inclusão leva à cooperativa nova a família que chegou por troca; os botões provisórios do topo da ficha saíram (os cartões usam as rotas da O4B).

## 19.0.6.32.0 — 2026-11-24 (onda 1 do ciclo do contrato)

MINOR. Plano aprovado em 24/11/2026 (conselho de 20/11, decisões D1–D11 do dono).

### Tarefa A — um titular por UC (P1, D11, S5)

- "UC ocupada" no balcão (`gz.recepcao.editar._gz_uc_ocupada`) passa a usar a regra do núcleo com a D11: recusa a UC
  com titular ativo de outra pessoa no MESMO convênio (o pedido aberto do autoatendimento no mesmo convênio continua
  ocupando a UC); em outra cooperativa/unidade, passa (antes recusava em qualquer convênio). A frase do balcão não
  mudou. Os quatro pontos que chamam (troca de UC do Editar, Corrigir, Contrato de Dependentes, Aprovar da área)
  passam o convênio.
- Testes `test_r4b_regras_do_dono.py` e `test_r4f_uc_aprovar_e_teto.py` ajustados à D11 (mesmo convênio recusa; outra
  cooperativa passa); `comum_r4.py`: o convênio do balcão é cooperativa (como os cinco de produção).

### Tarefa D — isenção de multa só do gestor (D7), data do pedido declarada (SEG-2) e trava da família

#### A data do pedido declarada para trás: o termo traz as duas situações e o gestor decide (SEG-2; D7; dono 24/11)
- Quando a isenção dos 7 dias depende de uma data de pedido registrada anterior a "agora − 1 h" (na hora de gerar o
  termo a saída já tem multa), o TERMO DE CANCELAMENTO traz por escrito: "Pedido de cancelamento declarado em
  dd/mm/aaaa às hh:mm, pelo <canal>, a confirmar pela Convsul. Confirmada a data, a saída é sem multa. Não
  confirmada, vale a multa de R$ X, conforme a cláusula de permanência."
- A data declarada continua sendo a data do pedido (e a do efeito, se confirmada). O convênio cancela na assinatura,
  como sempre; a multa fica "a conferir" e NENHUMA fatura sai antes do gestor.
- Na conferência, dois botões novos (só gestor/administrador): "Data confirmada — sem multa" (estado novo
  `data_confirmada`, efeito na data declarada) e "Não confirmada — cobrar a multa" (fatura e evento pelo caminho de
  sempre).
- Pedido pelo WhatsApp: a tela pede o print da mensagem (opcional), anexado junto com o termo assinado; o gestor o vê
  na conferência.
- Campos novos no termo (só o servidor grava): `gz_rc_saida_declarado_em`, `gz_rc_saida_declarado_canal`,
  `gz_rc_saida_sem_confirmar_em`, `gz_rc_saida_print`, `gz_rc_saida_print_nome`.
- A data de agora (e a data para trás que não decide a isenção) continua como antes.
- O registro "O associado quer cancelar?" avisa na nota quando a data é anterior a agora.
- O efeito do termo chama `gz_cancelar_contrato` com a marca do servidor `MARCA_ISENCAO` (a isenção conferida pelo
  balcão, ou a multa que espera o gestor): o V4 continua igual.

#### Testes
- `test_o1d_isencao_balcao.py` (tags `gz_o1d`, `gz_o1d_balcao`): termo com as duas situações; data confirmada → sem
  multa, efeito na data declarada; não confirmada → fatura pelo caminho de sempre; nenhuma fatura antes; recepção não
  decide; print do WhatsApp; data de agora e data para trás que não decide → como antes.

### Tarefa E — falecimento no núcleo (P3/C12)

* "Editar contrato" recusa INCLUSÃO (e a troca: sai um, entra outro) de dependente quando o titular tem falecimento informado ou confirmado, na prévia e de novo na gravação, com a frase que aponta "Transferir titularidade"; exclusão, cancelamento e correção de dados seguem livres (BUG-06 / C12).

## 19.0.6.31.0 — 2026-11-20 (pacote 0811z4: a origem da recepção por jeito de assinar)

MINOR. Origem nova (dado) e migração de dado; sem coluna nova.
- "Recepção" passa a "Recepção - Link Assinatura"; nova "Recepção - Assinatura Presencial" para o
  pedido da recepção em papel — o que nasce em papel (`_gz_origem_no_crm`) e o que passa a papel
  depois, no Plano B (`gz.contrato._gz_assinar_em_papel`). Outra origem (Comercial, anúncio) não muda.
- `migrations/19.0.6.31.0`: renomeia e move para "Presencial" os leads da recepção já em papel.
- Teste: `tests/test_2011_origem_recepcao.py`, vermelho contra 0811z3.

## 19.0.6.30.0 — 2026-11-19 (pacote 0811z: os termos do sistema antigo no arquivo por e-mail)

MINOR. Só dado, sem migração.
- `data/arquivo_email_tipos.xml`: "Arquivar por e-mail" ligado (uma vez) nos dois tipos do sistema
  antigo (exclusão e cancelamento, FR14): o PDF deles vai para o e-mail de arquivo dos contratos.
- Teste: `tests/test_1911_arquivo_antigo.py`.

## 19.0.6.29.0 — 2026-11-13 (pacote 0811t: o Plano B do papel)

MINOR. Sem migração.
- **Plano B (pedido do dono, 13/11):** o contrato que foi pelo celular e está "Esperando a assinatura"
  pode ser impresso e assinado em PAPEL quando o link não chegou ou o celular ficou sem bateria. Na tela
  do contrato ("Esperando a assinatura"), abaixo do "Não chegou? Reenviar": "O link não chegou ou o
  celular está sem bateria?" com "Imprimir PDF do termo" e "Anexar termo assinado (foto ou PDF)"; na
  ficha do Esperando, o botão "Link não chegou? Imprimir para assinar em papel". O link continua
  valendo até o papel ser anexado; anexado, o link do gz_sign é cancelado pela origem (sem aviso à
  pessoa), o termo fica "assinado em papel" e o pedido vai para "Para conferir". Se a pessoa assinar
  pelo celular antes, o papel é recusado. A pessoa continua recebendo as mensagens (o pedido não vira
  "termo em papel"). Critério único: `gz.clinica.adesao._gz_rc_plano_b()` (e `_gz_rc_pode_papel()`
  para imprimir/anexar). O teste antigo `test_pedido_eletronico_nao_anexa_papel` (a regra anterior)
  virou `test_pedido_eletronico_imprime_e_anexa_papel_plano_b` + o caso da assinatura no celular antes.

## 19.0.6.28.1 — 2026-11-12 (pacote 0811s: "Começar do zero" limpa de verdade)

PATCH. Só JS, sem migração.
- **"Começar do zero"** (aviso "Recuperamos o que você tinha digitado", em todo formulário com rascunho:
  Contrato novo, Editar, Corrigir, cancelamento, saída) apagava o rascunho e recarregava, mas a SAÍDA
  da página (`visibilitychange` "hidden" e o salvamento atrasado de 400 ms) gravava de novo o que estava
  na tela: a página voltava preenchida, com o mesmo aviso. Agora o botão desliga o rascunho da página,
  apaga, limpa o formulário e recarrega. Teste `test_bug_comecar_do_zero.py` (vermelho contra 400bacb:
  o aviso voltava e o nome continuava preenchido).

## 19.0.6.28.0 — 2026-11-12 (pacote 0811r, grupo B1: Definições com o rápido à mostra e o avançado recolhido)

MINOR. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Definições › Contratos › Gestão de Contratos: 17 → 3 à mostra (ligada, saída eletrônica, sessão). No avançado: links por token, dicas, roteiros, motivos de declínio, auditoria desde e o texto do WhatsApp. Ícone de prédio nos da unidade.
- UX-4: "Gestão de Contratos ligada" em "As cinco unidades lado a lado".

## 19.0.6.27.0 — 2026-11-12 (pacote 0811q, grupo A3: CLI-5, CLI-8, Q8)

MINOR. Sem migração.
- **CLI-5 (Q7)**: a janela dos 7 dias do núcleo (`_gz_janela_desistencia`, dentro de
  `gz_calcular_multa`) passa a ser a desta área — a assinatura do termo de adesão ou a adesão, pelo
  mesmo `_gz_prazo` do pedido de desistência e do termo de saída: o backend e a Gestão de Contratos
  são uma regra só. Testes antigos que cobravam multa no dia da adesão passam a conferi-la fora dos
  7 dias (`test_r3_corrigir`).
- **CLI-8 (Q6)**: o dependente acima da idade máxima do plano (filho/enteado; "Outro" pede a
  confirmação do parentesco) vira um item a mais no checklist da conferência — "Confere" e aprova,
  nada trava; a confirmação fica no histórico do pedido. O Aprovar aceita os itens c1…c99. O
  parentesco do pedido vai ao núcleo (`_gz_parentesco`) para a rotina da idade.
- **Q8**: a troca de titular entra no relatório de INCLUSÃO (tela, PDF e pacote), na linha "Troca de
  titular": o novo titular (CPF e UC), "Antes: <antigo>" e, sem o termo do novo titular assinado,
  "Termo do novo titular a assinar". Nenhum relatório novo; o envio continua manual.

## 19.0.6.26.3 — 2026-11-12 (BUG: "Continuar" do Contrato novo voltava à tela inicial)

PATCH, prioridade do dono. O aviso de fim de sessão procurava o primeiro `[data-gz-continuar]` da página; no
Contrato novo, era o "Continuar" do passo 1, que disparava a renovação da sessão sem token — o servidor recusava e
a página ia para /recepcao/contratos, perdendo o que foi digitado. O botão do aviso ganhou atributo próprio
(`data-gz-sessao-continuar`) e é procurado dentro do aviso. Teste `test_bug_continuar_contrato` (vermelho contra
6baf1a3). Sem migração.

## 19.0.6.26.2 — 2026-11-12 (ficha da família: contato sem caixa alta)

PATCH, só CSS. A faixa de contato herdava a caixa alta do cabeçalho ("SEM E-MAIL", "ATUALIZAR CONTATO"): volta ao texto
normal; só o rótulo (Celular/E-mail) fica em caixa alta. A grade de 2 colunas das pessoas saiu (a lista da base
não a aceita); ficam empilhadas.

## 19.0.6.26.1 — 2026-11-11 (ficha da família: contato no topo, duas colunas)

PATCH, só tela (pedido do dono 11/11 18:39). O contato (celular, e-mail, etiquetas, "Atualizar contato")
sai do cartão e fica logo abaixo do nome; a ficha fica com duas colunas — família 3/4 (as pessoas lado a
lado) e contratos 1/4; o cartão "Com o gestor" fica escondido por CSS (a função continua, como o
"Registrar para o gestor"). No celular e até 900 px, uma coluna. Sem migração.

## 19.0.6.26.0 — 2026-11-11 (pacote 0811n, grupo C: PRD-6, Q16, PRD-4)

MINOR. **Migração** `19.0.6.26.0/post-migrate.py`: o parâmetro `gz_portal_recepcao.inatividade_minutos`
(gravado `noupdate`) no 30 de fábrica vira 120; outro valor fica.
- **PRD-6 (Q12)**: a sessão da Gestão de Contratos fecha com **120 min** sem uso por padrão (era 30).
- **Q16 / UIX-09**: a gaveta "Histórico e notas" traz do lead (CRM) só as anotações de pessoa — sem
  mudança de estágio nem registro do sistema do CRM; "o mesmo registro do chatter…" vira "o mesmo
  histórico que o gestor vê no Odoo" e "Nota salva no histórico do pedido." (sem "chatter").
- **PRD-4**: "Gestão de Contratos: cancelamentos pedidos" vai para "Pendências do gestor" (mesmos grupos).

## 19.0.6.25.0 — 2026-11-10 (obra 0811, entrega 12 / 0811l)

PATCH. Relatórios: o mesmo relatório (tipo, convênio, período) baixado várias vezes faz UMA pergunta "Já enviou?", e o "Sim" e o "Desfazer" alcançam todos os downloads dele (dono, 10/11 13:01). A pergunta de segunda-feira do Meu dia (relatório à cooperativa: Sim / Não / Não havia novos associados) VOLTA (dono, 10/11 13:03). Hover do celular da ficha e do menu fixo só em telas com mouse.

## 19.0.6.24.0 — 2026-11-10 (obra 0811, entrega 11 / 0811k)

PATCH. Contrato de dependentes (Editar): duas colunas, 3/4 dados e 1/4 "O que vai acontecer"; o aviso "Recuperamos o que você tinha digitado" com "Começar do zero" vai para o cabeçalho, ao lado do "Como funciona" (vale para todo formulário com rascunho) (dono, 10/11 13:00).

## 19.0.6.23.0 — 2026-11-10 (obra 0811, entrega 10 / 0811j)

PATCH. Meu dia: a frase de abertura usa a largura toda (sem o limite de 70 caracteres que a quebrava antes da hora) (dono, 10/11 12:54).

## 19.0.6.22.0 — 2026-11-10 (obra 0811, entrega 9 / 0811i)

PATCH. O botão "Não é você? Sair" passa a ser só "Sair" (dono, 10/11 12:51).

## 19.0.6.21.0 — 2026-11-10 (obra 0811, entrega 8 / 0811h)

PATCH. Contrato novo: "Caso a pessoa esteja sem o celular, você poderá imprimir e dar a ela para assinar manualmente." (dono, 10/11 12:49).

## 19.0.6.20.0 — 2026-11-10 (obra 0811, entrega 7 / 0811g)

PATCH. Contrato novo: texto do topo com a opção de imprimir para assinar à mão; "Meu dia" e "Contrato novo" sempre com o visual de selecionados no menu; "Senha e verificação em duas etapas" fora do rodapé (só o administrador muda senhas) (dono, 10/11 12:41).

## 19.0.6.19.0 — 2026-11-10 (obra 0811, entrega 6 / 0811f)

PATCH. Ficha de conferência (dono, 10/11 12:24): celular só verde com o ícone (sem borda de botão); CPF e UC digitada em destaque; o passo a passo do "Falta:" (itens 1–3) num "?" no cartão das fotos; "Registrar para o gestor" escondido por CSS (a função continua).

## 19.0.6.18.0 — 2026-11-10 (obra 0811, entrega 5 / 0811e)

PATCH. Ligar: o "Para conferir" com o prazo VENCIDO também aparece no "Ligar" (e no cartão "Ligar hoje"), sem sair do "Para conferir" nem do "Meu dia" (dono, 10/11 10:29). Concluídos: sem o "Mais" — "Editar contrato" em destaque e "Baixar contrato (PDF)" e "Histórico e notas" como botões só de ícone, tudo numa linha (dono, 10/11 10:26).

## 19.0.6.17.0 — 2026-11-10 (obra 0811, entrega 4 / 0811d)

PATCH. Layout fluido (sem faixa vazia à direita); sem avisos que repetem o histórico; ficha Esperando com dados acima do "O que fazer" e coluna direita fixa; nada mascarado nas telas da equipe ("Último código", recusas da área, recusa do Contrato de dependentes); QR real com link de verificação no relatório; acabamento de design aprovado (conselho V5: checklist em seletor, "Aprovar · faltam N", fichas, filas, tabelas, Meu dia, celular, tema escuro, "Enviar…", "Baixar contrato (PDF)", filtro selecionado em teal claro, botões Baixar na linha do período).

## 19.0.6.16.0 — 2026-11-10 (obra 0811, entrega 3 / 0811c)

PATCH. Fidelidade ao mockup aprovado (Esperando com andamento e "O que fazer", ficha com foto e checklist no topo, cabeçalhos, dicas no "?", selos na fila, tabelas sem estouro); UC digitada inteira na ficha e redigitação dos 4 últimos números como antes da obra (sem a trava das 5 UCs); lembrete MANUAL "avise a cooperativa: X voltou" ao desfazer saída (BUG-01); pergunta única "Já enviou?"; multa do cancelamento conferida pelo gestor antes de faturar quando a unidade cobra; bloco "Saída" no vínculo do dependente; saídas no resumo semanal; sexo sem padrão e convênio já escolhido quando há um só; busca esconde a fila; Atendeu/Não atendeu no cartão do Ligar; textos e selo "Faltam fotos"; celular 320 px e relatório em cartões; sem teto por hora no envio do código; guarda de CSS fora da suíte.

## 19.0.6.15.0 — 2026-11-09 (obra 0811, entrega 2: visual novo da Gestão de Contratos + troca de contato)

MINOR. O visual do mockup aprovado em toda a área e a área ligada à troca de contato provada do núcleo.

* **Visual:** menu lateral em 4 grupos com contadores, topo fixo (busca, unidade, "Sessão fecha em",
  tema), celular com gaveta e barra inferior, tema claro/escuro (cookie `gz_rc_tema`), Montserrat.
  Meu dia, Para conferir, Esperando, Ligar, Concluídos e a busca; ficha de conferência com fotos
  fixas e checklist; Contrato novo em 3 passos; Contrato de dependentes (rota própria, parentesco
  com "Outro" por padrão); Exclusão ou cancelamento; ficha da família.
* **Relatórios:** Inclusão, Exclusão e Cancelamento; período em chips; só "Baixar relatório" e
  "Baixar pacote" (envio manual); CPF e UC inteiros no PDF e no pacote (O10); "Sim, enviei"/Desfazer;
  Auditoria; CEP consultado pelo servidor.
* **Contato:** "Atualizar contato" presencial (código no aparelho da pessoa; a recepção não vê o
  código nem o contato anterior); antes da assinatura o Corrigir muda celular e e-mail e o termo vai
  ao contato novo (O7); "Número errado" bloqueia o reenvio (Desfazer só de quem marcou, no dia); a
  recepcionista não troca o próprio contato pelo portal.
* **Família e gestor:** "Registrar para o gestor" (separação sem o titular, O9), Completar CPF,
  "Fez 18 sem CPF", contratos da família com 2ª via e "Não pediu esta cópia".
* Depende das versões desta entrega de gz_clinica 19.0.85.0.0 e gz_clinica_adesao 19.0.5.35.0.

## 19.0.6.14.0 — 2026-11-09 (obra 0811, entrega 1: segurança da conferência e do Editar)

MINOR (PROBLEMAS_v2 itens 1, 7 e 8; decisões O1 e O8 do conselho; CD-14). Sem mudança visual.

* **UC na conferência (item 1 + O1):** a ficha não recebe mais os últimos números esperados da UC; a
  comparação é só no servidor. No pedido de CADASTRO ainda não conferido, a UC digitada não aparece na
  ficha nem na lista: a tela diz "Confira na conta de luz". UC que não confere vira o ato
  `uc_nao_confere` no registro, sem dígitos. 5 erros em 24 h no mesmo pedido: o Aprovar para por 24 h e o
  gestor da unidade recebe UMA atividade. Teto de 300 aprovações por hora. Aviso novo: "A UC informada
  já é usada por outro titular deste convênio".
* **Sessão (item 7):** a renovação automática da sessão (a cada 3 h) não ressuscita mais uma sessão
  encerrada — o "Sair" e a troca de unidade valem de verdade.
* **Editar contrato (item 8):** o termo refeito usa sempre o e-mail do CADASTRO. Migração: tira o
  e-mail digitado dos termos ainda NÃO assinados e volta a parte/signatário ao e-mail do cadastro (o log
  do -u mostra "obra 0811 (item 8): ... antes, ... depois").
* **O8:** se o celular do pedido é usado por outro cadastro ou foi trocado há menos de 7 dias, quem
  preencheu o pedido não aprova — outra recepcionista ou o gestor aprova.
* **CD-14:** o prazo da desistência (7 dias) é contado no dia da unidade, não em UTC.
* Estrutura do visual novo (arquivos de estilo e script ainda vazios, fontes Montserrat, pontos de
  encaixe sem conteúdo): não muda nada na tela; o visual entra nas próximas entregas.
* Testes: ajudantes de formulário por lxml e guardas de CSP, de versão dos estáticos e de vazamento
  entre unidades.

## 19.0.6.1.0 — 2026-10-24 (FR13b: badge de 48 h e aviso)

PATCH (pedido do dono). Em "Esperando o associado", a idade vira badge (vermelho além de 48 h). O Meu dia
ganha "N contratos que dependem do associado estão parados há mais de 48 horas — vale uma ligação para
ajudar na conclusão." com link para a aba.

## 19.0.6.0.0 — 2026-10-24 (FR13: Meu dia em texto amigável e a pergunta de segunda-feira)

MINOR (pedido do dono, 24/10 16:27).

* **Meu dia em texto**: no lugar dos cartões, um bloco de boas-vindas no topo ("Olá, seja
  bem-vindo(a)! Alguns contratos precisam de sua atenção: temos 17 contratos vencidos, 1 precisa da
  sua ligação e 2 aguardam o termo assinado em papel."). Cada número é um link para a aba/filtro de
  antes; as partes com zero não aparecem; singular/plural certos; sem nada: "Tudo em dia por aqui.".
  No dia de envio do convênio (padrão sexta), "Ah! E hoje é SEXTA-FEIRA, dia de enviar o relatório das
  inclusões para a cooperativa." em negrito, laranja escuro (#8A3F00 sobre #FFF4E5), com link para o
  Relatório de inclusão (agora aparece no dia mesmo sem contrato "A enviar").
* **Pergunta de segunda-feira** (modelo novo `gz.recepcao.envio.semana`, uma linha por unidade e
  semana ISO, só pelo servidor): na segunda, ao abrir a área, a unidade com convênio responde "Você
  enviou o relatório de novos associados à cooperativa na última sexta-feira?" (o dia configurado).
  "Sim" / "Não havia novos associados": só volta na próxima segunda. "Não": registra o "não" do dia e
  volta no dia seguinte da mesma semana. POST com CSRF pela porta única (`/envio_semana`), unidade da
  sessão; ato `respondeu_envio` no registro; relatório semanal ao gestor com "Relatório à cooperativa
  (semana de dd/mm): enviado / não havia novos / não enviado (respondido Não N vezes) / sem resposta".
* Depende de `gz_clinica_adesao` 19.0.5.26.0 (prazo para conferir de 1 a 720 h: o "vencido" do Meu dia
  e da lista volta a seguir o prazo da unidade).

## 19.0.5.9.0 — 2026-10-24 (FR12e: botões de foto do contrato manual)

PATCH (pedido do dono). "Capturar conta de luz", "Capturar documento com foto" e "Capturar o verso do RG"
(Novo Contrato de Dependentes e Editar contrato) com fundo turquesa e texto branco; depois da foto tirada,
verde. Só CSS.

## 19.0.5.8.0 — 2026-10-24 (FR12d: dicas no topo)

PATCH (pedido do dono). A dica de cada tela sobe para o topo: logo abaixo das abas (listas, Relatório de
inclusão, Auditoria) e logo abaixo do título nas telas sem abas (ficha do pedido, Novo Contrato de
Dependentes, Editar contrato). Só posição/CSS.

## 19.0.5.7.0 — 2026-10-24 (FR12c: botões da conferência)

PATCH (pedido do dono). Na conferência, sai o "Voltar para a lista" de baixo (o "← Voltar para a lista" do
topo continua); "Aprovar e abrir o próximo" e "Algo não confere…" dividem a largura da coluna meio a meio.

## 19.0.5.6.0 — 2026-10-24 (FR12b: visual dos uploads da ficha)

PATCH (pedido do dono). Os uploads da ficha viram 4 botões limpos em grade 2×2 (1 coluna no celular):
três com contorno turquesa e o texto dentro ("Upload da …"), que abrem o seletor e enviam ao escolher (o
seletor nativo e o "Enviar" ficam escondidos), e "Capturar no balcão (câmera)" com contorno laranja.
Corrige também a regra que deveria esconder o "Enviar" com JS (perdia para `.gz-btn-mini`). Só CSS/HTML.

## 19.0.5.5.0 — 2026-10-24 (FR12: roteiro em HTML de verdade, botões de ligação, upload das fotos)

MINOR (retorno do dono, 24/10 14:48). **Roteiro**: o editor visual das Definições gravava o HTML
colado como TEXTO (`&lt;p&gt;`), e a tela "Ligar" mostrava as marcas. Os dois campos viram caixa de
texto simples que aceita HTML (rótulo "aceita HTML: <b>, <i>, <br>, <p>, <ul>/<li>"), gravada já
limpa; a tela continua sanitizando (só marcas de texto, sem atributos, variáveis escapadas). No
`-u`, UMA vez (marca `gz_portal_recepcao.roteiros_desescapados`), o valor salvo com marcas escapadas
é desescapado (sem a casca `<p>` do editor; emojis preservados). **CSS**: faltava uma `}` em
`area.css` desde o rebase da FR8 — todo o CSS da FR8/FR9/FR11 ficava dentro de
`@media (max-width: 640px)` e não valia no computador (botões crus, roteiro sem fundo, resultados
fora de coluna). Corrigido; "Número errado" e "Caixa postal" viram botões secundários
(`gz-btn-discreto`) numa linha abaixo dos três de resultado. A versão dos arquivos estáticos
(`VERSAO`) sobe junto, para o navegador baixar o CSS novo. **Lista "Esperando"**: sem "Capturar no
balcão" nas linhas. **Ficha (Esperando e Para conferir)**: abaixo das fotos, "Upload da conta de
luz atualizada", "Upload do documento com foto", "Upload da selfie" (`POST
/pedido/<id>/substituir`: porta, CSRF, código de ato, unidade da sessão, tamanho no controlador;
tipo, papel, campo e "antes da aprovação" pela mesma gravação da captura, `gz_capturar_foto`), o
"Capturar no balcão" ali como secundário (saiu do bloco de espera) e o alerta. A foto anterior fica
anexada a uma nota do histórico (também na captura do balcão) e sai na limpeza da LGPD; o pedido não
muda de estado por conta própria, nada vai ao associado, o termo não muda; a versão vista da
conferência muda (a aberta antes não aprova); registro `substituiu_foto`. Sem migração de esquema.
Atualizar com `-u gz_portal_recepcao`.

## 19.0.5.4.0 — 2026-10-24 (FR11: Editar no padrão, roteiros globais em HTML, Auditoria por período)

MINOR (pedidos do dono, 24/10 13:31). **"Editar contrato" no padrão** pelos dois caminhos (Concluídos
e tela "Ligar"): a causa era o `.gz-campo` (`flex: 1 1 280px`, feito para a busca em linha) dentro
da coluna flex da `.gz-grade` — a regra `flex: none` listava os formulários um a um e o `#gz-editar`
ficou de fora (nome, datas e selects com ~280 px). A regra passa a valer para todo campo da grade;
os dois caminhos abrem o mesmo endereço e o mesmo template (`editar_form`). **Roteiros da tela
"Ligar" globais e em HTML**: um texto para as cinco empresas (`ir.config_parameter`
`gz_portal_recepcao.roteiro_atrasado` / `.roteiro_retencao`), nas Definições com editor (só o
administrador); na tela, sanitizado (`html_sanitize` + só marcas de texto, sem atributos), com
{nome}, {unidade}, {convenio}, {pedido} trocados pelo valor ESCAPADO. Os textos por unidade da FR8
ficam sem uso; no `-u`, UMA vez, o texto da unidade ativa (ou o da primeira com texto) vira o
inicial do global. **Auditoria**: a ÚLTIMA aba, só os contratos ENVIADOS (com a data de envio),
filtro de período igual ao do Relatório de inclusão (pela data de envio), "Visualizar" e
"Imprimir" (PDF A4 da unidade: empresa + convênio + período, CPF inteiro, rodapé "Documento de uso
interno da Convsul.", teto por hora e registro "imprimiu_auditoria"). Saiu toda ação humana de
"Autorizado" (rota `/auditoria/autorizar`, marca em lote, contador); `autorizado_em` fica no banco,
sem uso. O cartão de sexta do "Meu dia" leva ao Relatório de inclusão; o relatório semanal troca
"aprovados não autorizados" por "a enviar à cooperativa"; dica padrão da aba nova. Sem migração de
esquema. Atualizar com `-u gz_portal_recepcao`.

## 19.0.5.3.0 — 2026-10-24 (FR8: aprovar e abrir o próximo, Meu dia, Ligar, Auditoria)

MINOR (pedidos do dono, 24/10). Conferência: o botão principal passa a **"Aprovar e abrir o
próximo"** (abre o próximo de "Para conferir" na ordem da lista, com o aviso "AUT/… aprovado ✓";
sem próximo, volta à lista com "Fila zerada") e "Voltar para a lista". **"Meu dia"** no topo da área:
cartões só do que tem algo (N vencidos → "Para conferir" filtrado; N para ligar; o gancho de
"aguardando papel assinado", escondido; no dia de envio do convênio — campo novo "dia de envio à
cooperativa", padrão sexta — "Hoje é dia de enviar o pacote à <cooperativa>", quando há contrato a
enviar). **Esperando → Ligar**: o pedido parado além do "Termo parado há (dias)" da unidade
(`gz_adesao_parado_dias`, o prazo que já existe) vai para "Ligar" com "Atrasado há N dias"; na ficha,
o bloco "ainda espera o associado" vai para o topo com "Ligar para o titular". **Tela "Ligar" única**
(aba Ligar, ficha atrasada, retenção do cancelamento): telefone grande, roteiro editável por unidade
(pedido atrasado e retenção; {nome}, {unidade}, {convenio}, {pedido}), "Reenviar link do contrato",
"Editar contrato" e os resultados (fechou — com "Reenviar o link agora?" —, declinou — motivo da
lista da unidade, encerra o pedido pelo fluxo de sempre —, não atendeu — volta amanhã —, número
errado e caixa postal); na retenção: manteve / mantém o cancelamento (registra o pedido como sempre)
/ não atendeu. Cada ligação no histórico do pedido e no registro; o relatório semanal ganha as
ligações por resultado, os declínios por motivo e os aprovados não autorizados. Aba nova
**"Auditoria"** (depois de Concluídos): os contratos do Relatório de inclusão com "A enviar" →
"Enviado em dd/mm" (marcado sozinho pela exportação, ponto único `_gz_marcar_enviado`) →
"Autorizado pela cooperativa" (à mão, uma ou em lote, com a data); o relatório mostra "já enviado em
dd/mm" na linha. Modelo novo `gz.recepcao.cooperativa` (só o servidor grava; não se apaga), campos
novos na unidade (roteiros, motivos, "Auditoria: acompanhar a partir de", dica da Auditoria), no
convênio (dia de envio) e no pedido (`gz_rc_ligar_depois`). Sem migração (colunas novas vazias).
Atualizar com `-u gz_portal_recepcao`. Integração (r10): rebaseado sobre a FR9 (19.0.5.2.0): o cartão
"N aguardando papel assinado" do Meu dia usa `_gz_rc_dominio_aguarda_papel` e abre o "Esperando" no filtro
"Termo em papel"; o pedido que espera o papel não vai para "Ligar" (nem atrasado). Retenção (conselho): o pedido
de cancelamento é registrado ANTES da ligação ("Registrar e ligar para o titular") e "Manteve o contrato" grava a
reversão no registro; "Auditoria: acompanhar a partir de" gravado no -u (só se vazio). R8b: o 1º motivo do
declínio volta a poder ser escolhido.

## 19.0.5.2.0 — 2026-10-24 (FR9: assinatura em papel, offline)

MINOR. Sem migração (opções novas no registro de acessos). Atualizar com `-u gz_contratos,
gz_contratos_clinica,gz_clinica_adesao,gz_portal_recepcao`. (A 19.0.5.1.0 é a da FR8.)

- **"Novo Contrato de Dependentes"**: abaixo de "Revisar e enviar para assinatura", a caixa **"A pessoa
  não tem celular e e-mail disponível no momento"**; marcada, celular e e-mail deixam de ser
  obrigatórios e liga **"Imprimir PDF para assinatura manual (offline)"** (desligado por padrão; o
  servidor também exige a caixa). Salva o contrato SEM enviar nada (registro `contrato_papel`) e abre
  o PDF do termo para imprimir, com uma folha final "Assinatura do titular" e "Data: __/__/____" (o
  modelo do termo não tem linha de assinatura; registro `imprimiu_termo_papel`).
- O pedido fica em "Esperando o associado" com o selo **"Aguardando termo assinado em papel"** (filtro
  "Termo em papel"), sem lembrete nem "Reenviar", e o botão **"Anexar termo assinado (foto ou PDF)"**:
  o arquivo é conferido como as fotos da área (JPEG/PNG sem metadados ou PDF sem senha), o termo vira
  "assinado em papel" (`gz_contratos`) e o pedido vai para "Para conferir" (registro
  `anexou_termo_papel`). A mesma pessoa pode aprovar (marca "preenchido e aprovado pela mesma pessoa").
- Fora da aba **Ligar** (não há telefone): `gz.clinica.adesao._gz_rc_aguarda_papel()` e
  `_gz_rc_dominio_aguarda_papel()` são o critério (para o "Meu dia" da FR8).
- 2ª via, relatório de inclusão ("Assinado em papel (anexo)", sem QR) e pacote para o convênio (o papel
  como foi anexado, `<termo>_<titular>_papel.jpg|png|pdf`) usam o papel quando o meio é papel.
- **Pacote para o convênio** (pedido do dono, 24/10): o ZIP passa a se chamar só CONVÊNIO (35
  caracteres, sem acento) + INTERVALO, ex. `COOPERA_-_COOPERATIVA_PIONEIRA_DE_E_17-10-2026_a_23-10-2026.zip`;
  os arquivos dentro não mudam.
- Testes `tests/test_fr9_papel.py` (etiqueta `gz_up_fr9`; tours a 390 com toque e a 1280).

## 19.0.5.0.0 — 2026-10-24 (FR6: botões laranja, pacote para o convênio, CPF na conferência, arrastar a foto)

MAJOR (pedidos do dono, 24/10). Sem migração (só uma opção nova no registro de acessos). Atualizar a
partir de `entrega-2310b` com `-u gz_portal_recepcao`.

- **"Novo Contrato de Dependentes" laranja** (lista e relatório): `gz-btn-laranja` — #EF781E com o
  texto escuro #2A1300 (contraste 6,2:1; nunca branco pequeno sobre laranja).
- **Relatório de inclusão**: "Ver" → **"Visualizar"** (laranja) na MESMA linha dos chips de período e
  das datas do intervalo; "Exportar PDF (A4 deitado)" → **"Exportar APENAS Relatório"** (o mesmo PDF);
  NOVO **"Exportar Pacote para Convênio (Relatório + Contratos)"** (`/recepcao/contratos/relatorio/pacote`,
  POST): um ZIP com o PDF do relatório e o PDF ASSINADO de cada termo das linhas (o do QR/comprovante;
  um termo em duas linhas vai uma vez), nomes limpos (`Relatorio_COOPERA_17-10_a_23-10.pdf`,
  `TADES-2026-0019_Thamys_Lima_da_Rosa.pdf`, `Pacote_COOPERA_17-10_a_23-10.zip`). Termo sem o PDF
  assinado, ou linha sem termo digital (papel): entra no `LEIA-ME.txt` (o pacote sai). Sem linhas → a
  mensagem, sem ZIP vazio; mais de 200 contratos (ou 150 MB) → "Escolha um período menor". As regras do
  PDF: porta única, unidade da sessão, convênio só da unidade, CSRF, teto de 10 por hora, registro
  **"exportou_pacote"** com "N contrato(s)" (e quantos foram para o LEIA-ME) e a linha "baixado" na
  trilha do gz_sign de cada termo que saiu (como a 2ª via). O ZIP é montado num arquivo temporário
  (`SpooledTemporaryFile`, 16 MB em memória).
- **CPF e celular sem máscara em toda a área** (dono, 24/10: "o celular e o CPF nunca podem ficar
  mascarados"): a ficha do pedido em todas as abas (titular e dependentes, "Celular confirmado"), as
  listas (Ligar), o resultado da busca, a tela de acompanhar ("Link enviado para o celular (48)
  99123-4567"), a revisão do Contrato de Dependentes, o Editar contrato e o registro de desistência.
  **Exceção**: o relatório de inclusão e o PDF (vão à cooperativa) continuam com o CPF mascarado (F10).
  A abertura da ficha fica no registro com o detalhe **"CPF e celular completos"** ("Abriu o pedido").
  Continuam mascarados (outros módulos ou texto livre): o "Último código" (aviso do gz_clinica_adesao),
  o histórico/gaveta (`texto_seguro`, 1710d) e o "antes → depois" da correção (o mesmo texto que o
  associado lê na página dele). A versão vista da conferência muda uma vez na atualização (a ficha
  traz o CPF inteiro): quem estiver com a ficha aberta durante o `-u` recarrega.
- **Foto da conferência**: com zoom, arrasta com a "mãozinha" (cursor grab/grabbing), com o mouse e com
  o dedo (pointer events, `touch-action: none` só com zoom — sem zoom o dedo rola a página); Ctrl +
  roda (e o pinçar do touchpad) amplia; girar continua; trocar de foto ou voltar ao zoom 1 centraliza;
  o arrasto tem limite (a foto não some). JS próprio (`area.js`), sem biblioteca.
- **Contrato de Dependentes**: o código da assinatura sai por **WhatsApp e e-mail** (FW2: CPF novo → o
  celular e o e-mail digitados; CPF com cadastro → os canais DO CADASTRO) — agora com teste de ponta a
  ponta pela área; os textos da tela (cartão final, revisão, acompanhar e a dica do e-mail) dizem
  "WhatsApp e e-mail".
- Testes em `tests/test_fr6.py` (etiqueta `gz_up_fr6`; tours a 390 com toque e a 1280).
- Assinatura em papel (offline): NÃO entra nesta versão (ver `notas_r6.md`: o termo só fica
  "assinado" pelo gz_sign; o caminho de papel pede `gz_contratos`).

## 19.0.4.9.0 — 2026-10-23 (textos do Contrato de Dependentes)

PATCH (pedido do dono, 23/10). Botão "+ Contrato de Dependentes" passa a "Novo Contrato de Dependentes"
(lista e relatório). Na tela do contrato, a frase "Preencha os dados e envie o link. A pessoa assina no
celular dela, ESTEJA AQUI NO BALCÃO OU NÃO." vira alerta laranja (`gz-alerta gz-alerta-balcao`). Só texto e CSS.

## 19.0.4.8.0 — 2026-10-23 (FR5: relatório de inclusão só com dependentes; "Concluídos")

MINOR (pedido do dono, 23/10). Relatório de inclusão: **só entra o que tem dependente** — a adesão
(contrato novo) com 1+ dependente e a inclusão de dependente; o contrato novo só do titular fica fora
(o relatório serve para a cooperativa autorizar o desconto adicional na fatura de energia). Sem o
filtro **"Tipo"** (tela, rota e o "Tipo: …" do cabeçalho do PDF; o rótulo na linha continua). Sem o
seletor de **convênio**: vale o da unidade ("Unidade que atende"); unidade sem convênio → "Esta
unidade não tem convênio cadastrado. Fale com o gestor."; com mais de um, o seletor aparece só então
(sem "Todos"). A tela fica com Período, Ver e Exportar PDF; o relatório abre direto no período
padrão (7 dias). A aba **"Resolvidos" passa a "Concluídos"** em todo texto visível (aba, contador,
rótulo da dica nas Definições, "Dica: Concluídos"); a chave técnica `resolvidos` (URL
`?aba=resolvidos`) não muda. A dica padrão do relatório não manda mais escolher o convênio. Sem
migração. Atualizar a partir de `entrega-2210b` com `-u gz_portal_recepcao`.

## 19.0.4.7.0 — 2026-10-22 (FW2: selo do celular e o aviso do código)

MINOR. Na conferência, ao lado de "Celular confirmado", o selo discreto **"Celular não confirmado
(código chegou só por e-mail)"** quando o WhatsApp não aceitou o envio do código confirmado. No pedido
que espera o associado e na tela "Link enviado" (acompanhar a assinatura), **"Último código: …"** —
o mesmo aviso que a pessoa viu (WhatsApp e/ou e-mail, mascarados), atualizado sozinho. Sem migração.

## 19.0.4.6.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — modo restrito do WhatsApp na Gestão de Contratos: Reenviar, enviar o contrato de
dependentes/aditivo, corrigir no balcão e devolver ao associado são envio manual (saem). O
"Esperando" não promete lembrete automático e mostra a mensagem automática retida ("Use Reenviar se
precisar."). A rotina de expurgo não tem mais `active` no XML. Sem migração.
## 19.0.4.5.0 — 2026-10-22 (R4f: segurança do r4e)

PATCH (só código; sem migração). Atualizar a partir de `r4e` com `-u gz_portal_recepcao`.

- **R4e-B1**: o APROVAR da área confere a regra do dono "só um titular por UC" no pré-cadastro
  (o 4º caminho, o mais comum: o cadastro do site). A UC do pedido, pelos dígitos (a mesma
  normalização das outras checagens), com titular ATIVO de outra pessoa em qualquer convênio e
  unidade → recusa com o texto do aluguel; nada é aprovado. Outro pedido ABERTO com a mesma UC não
  trava a aprovação (`_gz_uc_ocupada(so_titular=True)`), para dois pedidos não se bloquearem.
- **R4e-I1**: a recusa "esta UC já tem titular" nas prévias (Editar e o "revisar" do Corrigir) conta
  no MESMO teto do Contrato de Dependentes (`contrato_novo` + `contrato_negado`, 30 por hora) e é
  registrada como lá (`contrato_negado`, campo "uc"); no teto, a prévia responde "Muitas tentativas
  nesta hora" antes de olhar a UC.
- Testes em `tests/test_r4f_uc_aprovar_e_teto.py`.

## 19.0.4.4.0 — 2026-10-22 (R4e: os BAIXOs da auditoria funcional R4)

PATCH (só código; sem migração). Atualizar a partir de `r4d` com `-u gz_portal_recepcao`.

- **Assistente de arquivar**: quem tem QUALQUER outro grupo interno além de "Conferência da unidade"
  (ex.: "Recepção (Clínica)": agenda, check-in) não é arquivado; o aviso lista "Não arquivado: <nome>
  usa também <grupos>" (o administrador resolve à mão). Grupos técnicos (modo desenvolvedor,
  multiempresa, multimoeda, exportar) não contam. O campo de usuários só oferece internos.
- **Aditivo e termo de exclusão** (pedidos que se encerram sozinhos na assinatura) não disparam mais
  o aviso "… para aprovar" ao responsável (notificação, e-mail "termo assinado" e a atividade
  "Conferir…" fechada no mesmo instante): o gatilho (`_gz_avisar_envio(assinado=True)`) olha se o
  pedido vai para a conferência (`_gz_rc_encerra_na_assinatura`, a mesma regra que o encerra).
- **Editar, titular sem e-mail**: o motivo do "Não tem e-mail" vem preenchido com o último motivo
  registrado (pedido de adesão, Corrigir ou Editar anterior), editável; o motivo do Editar fica
  registrado no pedido (`t_sem_email_motivo`).
- Testes em `tests/test_r4e_achados_r4.py` e `test_r4_transicao` (+1).

## 19.0.4.3.0 — 2026-10-22 (R4d: o aviso à cooperativa é manual)

MINOR (campos novos no pedido; `-u gz_portal_recepcao`). Decisão do dono: a comunicação com a
cooperativa é MANUAL e ativa da recepcionista.

- Troca de UC e exclusão de dependente assinadas **não criam mais atividade** para os responsáveis
  da unidade (a do R4 na troca de UC saiu; a da exclusão, do R4b, também). Sem e-mail, sem fila.
- Em vez disso, o **lembrete** no pedido (`gz_rc_coop_lembrete`, só do servidor): a lista da área
  mostra, discreto e em qualquer aba, "Lembrete: avise a cooperativa — UC antiga X → nova Y" /
  "Lembrete: avise a cooperativa — exclusão de <dependente> da UC X" (também na linha do
  Resolvidos), com o botão **"Já avisei"** (POST pela porta, código de ato): só grava a nota no
  histórico do pedido (quem, quando), o registro de acesso "avisou_cooperativa", e o lembrete some.
  O lembrete não vence com os 30 dias do Resolvidos.
- Relatório semanal ao gestor: "Lembretes de cooperativa em aberto: N" (só a contagem).
- Testes em `tests/test_r4c_lembrete_cooperativa.py`; `test_r4_editar` e `test_r4b_exclusao_cooperativa`
  ajustados (sem atividade).

## 19.0.4.2.0 — 2026-10-22 (R4c: ajustes do dono sobre o r4b)

PATCH (só código; sem migração). Atualizar a partir de `r4b` com `-u gz_clinica,gz_portal_recepcao`.

- **Só um titular por UC** (regra do dono), em qualquer convênio e unidade, na ÁREA: troca de UC
  (Editar), **Contrato de Dependentes** e **Corrigir** recusam a UC que já tem titular ativo (ou outra
  família, ou pedido em andamento de outra pessoa) com "Esta UC já tem um titular ativo. Se a pessoa
  anterior se mudou (casa alugada, por exemplo), ela precisa cancelar o contrato dela para liberar a UC
  para um novo titular. Fale com o gestor." — sem revelar quem nem onde (SQL que só conta).
- **Cópia por e-mail**: o aditivo do Editar que revisa o e-mail leva o e-mail NOVO na parte do termo
  (o `gz_sign` manda a cópia assinada ao e-mail do signatário); a cópia por e-mail dos termos já saía
  (produção com "Enviar cópia assinada ao concluir" ligada) — teste de guarda.
- Testes em `tests/test_r4b_regras_do_dono.py`; `test_r4_concorrencia` com UC única por rodada.

## 19.0.4.1.0 — 2026-10-22 (R4b: a exclusão avisa a cooperativa)

PATCH (só código; sem migração).

- Decisão do conselho sobre o R4: a exclusão de dependente pela área, ao ser ASSINADA pelo titular,
  cria a tarefa "Avisar a cooperativa: exclusão de <dependente> da UC X" para cada responsável do
  autoatendimento da unidade, no termo de exclusão (a mesma âncora da troca de UC, no aditivo), com a
  nota no pedido. A cobrança na conta de luz muda.
- **R4-B1** (segurança, decisão do conselho): na área, a UC de família ativa em QUALQUER convênio ou
  unidade (e de pedido aberto de qualquer unidade) → "Esta UC precisa do gestor. Fale com ele.", sem
  revelar de quem é; o mesmo no pedido de assinatura e na assinatura (`gz_clinica` 19.0.84.8.0).
- **Datas do termo original** (decisão do dono): a correção (R3) passava o aceite ao termo corrigido com
  a data de agora; agora o documento passa e a DATA do aceite fica a do original. Teste de que exclusão
  e troca de UC não mudam adesão, início, permanência, aceite nem os prazos dos dependentes.
- Atualizar com `-u gz_clinica,gz_contratos_clinica,gz_portal_recepcao`.
- Testes: `tests/test_r4b_exclusao_cooperativa.py`, `tests/test_r4b_regras_do_dono.py` (tag `gz_up_fr4`).

## 19.0.4.0.0 — 2026-10-22 (FR4: R4 da Gestão de Contratos — troca de UC, exclusão, desistência, relatório ao gestor e transição)

Atualizar com `-u gz_clinica,gz_contratos_clinica,gz_clinica_adesao,gz_portal_recepcao`. Sem migração: as colunas
novas nascem vazias; a tabela `gz_recepcao_desistencia` nasce nova; a sequência e a rotina semanal
nascem uma vez (`noupdate`). O `ondelete` de `gz_recepcao_correcao.pedido_id` passa a `restrict` (o
`-u` refaz a chave estrangeira).

- **Troca de UC pelo "Editar contrato"** (F5, A4): UC nova exige a foto da conta de luz nova e o
  "a conta está no nome do titular"; vira aditivo (bloco `uc`); assinado, a família toda passa à UC
  nova sem multa e sem reiniciar a permanência (`gz_clinica`), e cada responsável da unidade recebe
  a tarefa "Avisar a cooperativa: UC antiga X → nova Y" (no termo) com a nota no pedido. UC de outra
  família ou de outro pedido aberto → "fale com o gestor".
- **Excluir dependente pela área**: "Sai do contrato" (pedido do titular, mudou, outro) gera o termo
  de exclusão que já existe; o dependente sai quando o titular assina. Com multa ou permanência
  pendente DELE (`gz_calcular_multa`, `gz_permanencia_ate` do `gz_clinica`), a área não exclui:
  "procure o gestor".
- **Registrar o pedido de desistência/cancelamento** (A3; `/recepcao/contratos/cancelamento`): CPF do
  titular, dia e hora, canal, quem atendeu; os 7 dias da assinatura (ou da adesão, o mais
  favorável); registro imutável `gz.recepcao.desistencia` (CANC/AAAA/NNNNN) com a tarefa a cada
  responsável e notas; **nada é cancelado**.
- **Relatório semanal ao gestor** (rotina semanal, por unidade ligada, e-mail aos responsáveis):
  correções por recepcionista, preenchidos e aprovados pela mesma pessoa, "Não fui eu", pedidos de
  cancelamento, tempo médio de conferência, mensagens não entregues — sem dado do associado.
- **Transição dos links por token**: chave por unidade "Links por token da página de termos
  desligados" (padrão desligada); ligada, a página por token mostra "Esta página foi substituída
  pela Gestão de Contratos", sem dado, e os links só daquela unidade deixam de valer (nada apagado;
  reversível); gerar/prorrogar recusados. Assistente "Arquivar a Conferência da unidade" (só
  arquiva; reativar desfaz).
- **R3-B1** (auditoria de segurança do r3): o pedido com correção registrada ou termo assinado não
  se apaga ("arquive em vez de apagar"); a limpeza LGPD do sistema deixa esses de fora;
  `gz.recepcao.correcao.pedido_id` com `ondelete="restrict"`.
- **Auditoria funcional do r3:** S.3-1 (Corrigir/Devolver/"Gerar novo termo" do pedido "Só titular" — a
  causa no `gz_clinica_adesao` 19.0.5.21.0); S.3-2 (vencido o termo corrigido, a lista diz "continua
  valendo (a correção não foi assinada)"); S.3-3 (Corrigir de pedido sem e-mail: "Não tem e-mail" com o
  motivo, A8; sem o exemplo mascarado "•••").
- Testes: `tests/test_r4_*.py` (tag `gz_up_fr4`).

## 19.0.3.0.0 — 2026-10-22 (FR3: R3 da Gestão de Contratos — corrigir, devolver, editar contrato e reassinar)

Atualizar com `-u gz_clinica,gz_contratos_clinica,gz_clinica_adesao,gz_portal_recepcao` (o
`gz_clinica` recarrega os 15 módulos que dependem dele; ver o CHANGELOG dele). Sem migração: as
colunas novas nascem vazias pelo `-u`; a tabela `gz_recepcao_correcao` nasce nova.

- **Corrigir dados** (associado presente, `/pedido/<id>/corrigir`): nome, nascimento, endereço, UC
  (UC nova exige a foto da conta nova) e dependentes (nome, nascimento, CPF por idade). CPF e
  celular do titular travados. "Como você confirmou?" (documento, conta de luz, foto do pedido).
  Revisão com o antes → depois do SERVIDOR; a correção gera um **termo novo completo**; o assinado
  vale até o novo ser assinado (`gz_rc_vigencia = em_substituicao`) e então vira **"Substituído"**
  (guardado, íntegro); o aceite do vínculo passa ao termo novo na assinatura. Recusa ou abandono do
  novo: o antigo continua valendo; o encerramento automático de 30 dias não derruba o pedido.
  O associado recebe a mensagem `corrigido_recepcao` (com "Não pediu esta correção?") e assina
  com **código novo**.
- **Devolver ao associado** (`/pedido/<id>/devolver`): o texto do que corrigir vai na mensagem com
  o link; a correção dele segue a mesma regra de vigência.
- **Editar contrato** (Resolvidos e BUSCAR, `/editar/<vínculo>`): o formulário preenchido; mudança
  de dados gera um **termo aditivo** (gz_contratos_clinica) que vale ao ser assinado — permanência
  e multa não mudam (A4); só dependentes novos = a inclusão de sempre. O pedido só de aditivo se
  conclui na assinatura, sem lead e sem "Aprovar".
- Registro imutável de cada correção (`gz.recepcao.correcao`: quem, quando, como confirmou,
  termos antigo e novo, o que mudou com o CPF mascarado); gestor e administrador leem.
- "Corrigir", "Devolver" e "Editar contrato" ligados (antes "em breve").
- **Relatório de inclusão:** o CPF com a máscara da área (`***.456.789-**`).
- **Achados do R2:** celular de usuário interno/da área ou de outro contato recusado no Contrato de
  Dependentes (R2-M1), e "preenchido e aprovado pela mesma pessoa" marcado (`gz_rc_mesma_pessoa`,
  para o relatório do R4); CPF de outra unidade com mensagem genérica e recusas no teto por hora
  (R2-B1); "Não fui eu" descarta as mensagens abertas ao solicitante e a fila recusa envio novo
  (R2-B2); "Reenviar o link" das fotos com chave própria por reenvio (só diz "reenviado" quando a
  mensagem nasceu); CSP `form-action` com `https://api.whatsapp.com`; a observação do "Pedir nova
  foto" vira frase.
- Testes: `test_r3_corrigir`, `test_r3_devolver_editar`, `test_r3_achados_r2`,
  `test_r3_concorrencia` (dois cursores), `test_r3_seguranca`, `test_r3_tours` (390/1280).

## 19.0.2.0.0 — 2026-10-22 (FR2: R2 da Gestão de Contratos — conferir, Contrato de Dependentes e Relatório de inclusão)

Atualizar com `-u gz_portal_recepcao` (sem `-u gz_clinica`, sem o financeiro). Sem migração: as
colunas novas (pedido, convênio, empresa) nascem vazias pelo `-u`; a tabela `gz_recepcao_ato` nasce
nova; a origem "Recepção" do CRM (`utm.source`) é criada uma vez (`noupdate`). Tudo pela porta única
do R1; cada ato chama a função que a equipe já usa no Odoo ("chama, não copia"), em `sudo` com a
unidade escolhida, e o autor no chatter é a recepcionista.

- **Conferência**: checklist "Confere / Não confere" (nada marcado; inclusão: 2 itens), a UC
  conferida pela digitação dos 4 últimos números, "Aprovar" só com tudo "Confere" e com a **versão
  vista** (o pedido não mudou desde que a ficha abriu; guardada em `gz_rc_versao_aprovada`),
  diálogo "Aprovar o contrato de …?" → `action_aprovar`. Recusas das regras aparecem mascaradas.
- **"Algo não confere…"**: pedir nova foto (assistente "Pedir documento"; o termo não muda, com a
  prévia da mensagem da unidade), não aprovar M1–M5 (assistente "Recusar/Encerrar"; M3 encerra,
  M5 escrito), **"Não fui eu"** (encerra SEM mensagem nenhuma, `gz_rc_suspeita_*`, atividade para
  o responsável da unidade). "Corrigir" e "Devolver ao associado" aparecem desligados ("em breve",
  R3).
- **Esperando**: o próximo lembrete automático (gancho H5), "Capturar no balcão" (câmera ou
  arquivo; gancho H1 com a marca do servidor; `Permissions-Policy: camera=(self)` só nessa página e
  no contrato) e "Reenviar o link" (assinatura ou fotos; teto de 10 min, D-R3).
- **Ligar**: "Ligar" mostra o número só depois do clique (registrado), Atendeu / Não atendeu /
  Número errado (chatter, registro e as tentativas na linha).
- **Gaveta**: "Nova nota" grava no chatter do pedido (`_message_log`: nota interna, autora = a
  recepcionista, sem notificar).
- **WhatsApp**: "Conversar no WhatsApp" é um POST que registra e redireciona ao wa.me com o texto da
  unidade (`gz_rc_whatsapp_texto`; padrão do protótipo); o número nunca vai ao HTML.
- **2ª via**: "Baixar Contrato PDF" (conferência e Resolvidos), na trilha do gz_sign ("baixado") e
  no registro da área.
- **Contrato de Dependentes** (F14/F15): formulário completo (titular, CPF por idade, "Não tem
  e-mail" com motivo, CEP pelo ViaCEP, UC, fotos, dependentes), revisão, "Salvar e enviar o link"
  (`_gz_pedido_novo` H2 → captura H1 → `_gz_salvar_titular` H3 → `_gz_incluir`; o "recebido" sai NA
  HORA), acompanhamento ("Não chegou? Reenviar", "Voltar para a lista", "Conferir e aprovar
  agora"); a pessoa assina no celular dela com o código (a área nunca autentica nem assina); lead
  do CRM pelo caminho de sempre com a origem "Recepção" (D-R2); CPF com cadastro e outro celular:
  recusado (troca de celular é presencial).
- **Relatório de inclusão** (F10, A11, D-R1): convênio obrigatório e só da unidade, períodos (dia
  anterior, 7, 15, 30, intervalo), tipo; fonte = eventos de adesão/inclusão do vínculo; CPF com o
  meio escondido; QR da URL de verificação do gz_sign gerado no servidor (SVG embutido); PDF A4
  deitado, rodapé só "Documento de uso interno da Convsul." + quem gerou/quando/página; sem totais;
  ver e exportar registrados. Campos informativos no convênio: periodicidade e e-mail da
  cooperativa.
- **Dicas** exatamente as do protótipo, com as do relatório e do contrato (editáveis por unidade).
- **Concorrência**: o pedido travado no começo de cada ato, o **código de ato** (`gz.recepcao.ato`,
  INSERT … ON CONFLICT: duplo clique e repetição da rede não refazem nada), savepoint, mensagens só
  pela fila, tudo gravado antes da sessão (FN7).
- **R1-B1 (segurança do pr1)**: a recepcionista não grava mais o próprio nome, e-mail, telefone,
  foto nem assinatura por RPC (`res.users.write`, só o administrador).
- **Auditoria funcional do pr1, R-1**: o assistente "Dar acesso à Gestão de Contratos" funciona
  com a unidade fora do seletor de empresas do administrador (antes: "Access Error" em inglês); a
  unidade que o administrador não tem é dita em português.
- **Auditoria funcional do pr1, R-2**: os avisos da conferência e da "Para conferir" vêm do ESTADO
  atual do pedido (documentos faltando, documento pedido, sem e-mail, cadastro existente, UC de
  outro titular, termo recusado/vencido, troca de celular, dependente a conferir, possível
  duplicidade) — o texto livre `alertas` (que só acumula) não é mais lido pela área.
- Correção do R1: o ambiente da área cai no `en_US` quando o `pt_BR` não está instalado (antes:
  "Invalid language code" fora de uma requisição).

## 19.0.1.0.0 — 2026-10-22 (FR1: Gestão de Contratos, R1 somente leitura)

Módulo novo. Instalar com `-i gz_portal_recepcao` (sem `-u gz_clinica` nem do financeiro). Nada muda
enquanto nenhuma unidade liga a chave "Gestão de Contratos ligada" e ninguém recebe o grupo.

- **Grupo "Gestão de Contratos (recepção)"**: implica só o portal; sem privilégio, sem ACL e sem
  regra em modelo de negócio. Dado e tirado pelo assistente "Dar acesso à Gestão de Contratos"
  (Configurações › Usuários e empresas; só o administrador). Travas: nunca no usuário modelo do
  portal; nunca responsável pelo autoatendimento de uma unidade (os dois lados de cada relação).
- **Porta única** (`gz.recepcao.porta`): toda rota sob `/recepcao/contratos` lê o usuário, as unidades
  (as do usuário com a chave ligada) e a unidade escolhida a cada requisição; recusa = o mesmo 404
  neutro; leitura em `sudo` com o domínio da unidade e o contexto limpo. Varredura reprova rota da
  área sem a porta.
- **Login e conta**: depois do login (inclusive depois do 2FA do usuário), a área; `/my`, `/my/home` e
  `/my/account` levam à área; `/my/deactivate_account` fechado para o grupo.
- **Sessão**: fecha depois de N minutos sem uso (padrão 30, `gz_portal_recepcao.inatividade_minutos`,
  em Definições), só para a sessão da área — também o RPC da mesma sessão.
- **Telas** (layout próprio, sem `website.layout`; CSS, JS, fontes e logos do módulo; CSP só do
  próprio site): topo (unidade, contador, nome, "Não é você? Sair"), BUSCAR (nome, CPF completo ou UC;
  POST; só a unidade), abas Para conferir / Esperando o associado (filtros) / Ligar / Resolvidos (30
  dias), conferência lado a lado só leitura (fotos com zoom, girar e marca-d'água; checklist que
  destaca o par), gaveta "Histórico e notas" (o histórico mascarado da 1710d, lendo pedido e lead),
  dicas por unidade (F17).
- **Fotos** pela rota da área (lista branca de campos), cada abertura no registro de acessos
  (`gz.recepcao.log`, imutável; 12 meses / 30 dias), `no-store`, teto por hora.
