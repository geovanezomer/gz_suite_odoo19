# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.43.1.2 — 2026-12-17 (RT27 E4: F3 tempo 2)

PATCH, só testes. Os testes F6 (`test_numeros_financeiros.TestTributosFederais`) passam a testar
`account.move._gz_percentuais_12741()` (gz_emissao_notas_focus 19.0.18.16.0), pelo campo técnico
`gz_nfse_tributo`; `_get_fiscal_tax_values` só avisa no log até sair (E13).

## 19.0.43.1.1 — 2026-12-15 (obra ARQ, limpeza 1)

PATCH. Sem migração, sem efeito externo observável.

- Só log: `account.account.gz_aplicar_classificacao_padrao` passa a registrar `warning` ("método marcado para remoção chamado") a cada chamada, para a janela de 30 dias; nada mais muda. Teste `test_limpeza_log_0612`.

## 19.0.43.1.0 — 2026-11-12 (pacote 0811r, B2: "O que falta configurar" na tela)

MINOR. Sem migração. Depende do `gz_base` (já vinha pelo gz_emissao_notas_focus).
- `models/gz_pendencias_configuracao.py`: as verificações de diários (falta de banco, venda,
  compra, caixa; conta arquivada; sem conta padrão), categorias de produto, conta de caixa
  própria, produtos de serviço, impostos de venda e comissão saíram do gz_mcp e moram aqui,
  somadas no ponto `res.company._gz_pendencias()` do gz_base. Mesmos textos, gravidades e ordem;
  cada item ganhou o atalho (Diários, Categorias, Plano de contas, Produtos, Impostos, Comissões).
  Não confundir com a tela "Pendências" (financeiro do dia a dia, `gz.pendencias.financeiro`).

## 19.0.43.0.1 — testes do motor antigo pulam com a ponte instalada (11/10/2026)

Integração da conciliação v2 (decisão V22, V-A). PATCH: só testes.

* `tests/_ponte.py` (`pular_se_ponte`): com `gz_conciliacao_financeiro_br`
  instalado, o motor antigo de sugestão/aceite fica desligado por desenho, e
  quatro testes de `test_fila.py` passam a `skipTest` com o motivo "motor
  antigo desligado pela ponte gz_conciliacao_financeiro_br (V-A); remover na
  V-B": `test_calcular_grava_o_que_o_arbitro_devolve`,
  `test_arbitro_que_quebra_nao_derruba_a_importacao`,
  `test_aceitar_todas_pula_nota_e_transferencia`,
  `test_confirmar_fatura_nao_vai_em_lote`. Sem a ponte, rodam como antes.

## 19.0.43.0.0 — D-9: transferência de grupo não lança mais no banco (11/10/2026)

Tarefa T15 do conselho da conciliação v2 (correção de causa, sem depender de
`gz_conciliacao`). MAJOR porque muda o lançamento gerado pelo wizard.

**Correção (muda lançamentos)**
* `gz.transferencia`, modo grupo: as pernas **deixam de lançar na conta do
  banco** (`default_account_id` do diário). Antes, o banco era movimentado
  duas vezes (perna + linha do extrato) e, aberto a partir da linha, o
  wizard tentava casá-la com a perna do banco, criando uma segunda linha de
  liquidez no move do extrato; o erro era engolido por `except Exception` e
  o move do extrato ficava em rascunho com 2 linhas no banco.
* Novo desenho: em A, débito na conta de trânsito entre estabelecimentos
  (1.01.01.12.00, `_gz_conta_liquidez`) e crédito na conta de
  transferências internas de A (`res.company.transfer_account_id`); em B,
  débito na de B e crédito na de trânsito. Cada empresa fica com um item
  aberto na sua conta de transferências, que a linha do extrato concilia.
* Removidos `_gz_conciliar_extrato_grupo` e o `except Exception` que
  engolia o erro: o wizard **nunca altera o move do extrato**; chamado a
  partir de uma linha (`gz_linha_extrato_id`), só registra as pernas.
* Sem conta de transferências internas (ou sem permitir conciliação) na
  empresa de origem ou de destino → erro acionável antes de criar qualquer
  perna.
* Transferências já lançadas no formato antigo **não são reescritas** (a
  ponte T14 as lista para o Gestor). Nenhum campo removido, tela intacta.
* Testes: `tests/test_transferencia_grupo_d9.py` (8, suíte padrão);
  `test_prova_transferencia.py` (gzc_prova, 2) verde — a última asserção do
  2º teste passou de "linha conciliada pelo wizard" para "linha conciliável
  contra o item aberto", porque o wizard não toca mais o extrato.

## 19.0.42.16.1 — Caminho v2: ajustes da conferência em setembro real (11/10/2026)

* Retenção do cliente lançada como **linha de produto** da fatura (GPR,
  FAT/2026/00001: IRRF, CSLL, PIS e COFINS a compensar) recebia parte do
  caixa e ia para "não classificado" (R$ 1.813,89). Na nota, o rateio usa as
  linhas de produto do lado oposto à conta a receber/pagar.
* Mútuo ou transferência cuja contraparte **no extrato** é um terceiro (o
  vendedor do lote em Içara, a empregada da filial, a cooperativa que pagou
  na conta da matriz) não "circulou entre as empresas": vai para "Pago por
  conta de outra empresa do grupo" / "Recebido em nome de outra empresa do
  grupo", com quem recebeu ou pagou como destinatário.
* Testes: `TestAjustesSetembroReal` (2).

## 19.0.42.16.0 — Caminho do Dinheiro v2: para quem não é contador (10/10/2026)

Prompt "Caminho do Dinheiro v2". Testes em `tests/test_caminho_v2.py`
(19); os de rateio, visão, intragrupo e tela falham no código anterior.

**Correção (muda números)**
* **3.2 — rateio pela natureza do documento** (`_linhas_de_natureza`). Antes,
  havendo uma linha de resultado no documento quitado, só ela entrava no
  rateio: o DAS de R$ 18.852,51 ia inteiro para "Contingências" por causa
  de R$ 543,77 de multa; a retenção com R$ 0,01 de juros ia inteira para
  "Financeiro"; o pagamento de nota com juros ia inteiro para os juros.
  Agora: nota fiscal → linhas de produto (o líquido pago); lançamento →
  todas as linhas do lado oposto, cada uma na sua proporção; perna de
  passagem segue a conciliação até a nota.
* **Repasse entre empresas**: a perna da empresa irmã que só baixa um título
  (receita da cooperativa recebida na conta da matriz) segue até a nota —
  é receita, não "transferência". `_par_quita_titulo`.

**Visão para leigo** (`models/gz_caminho_visao.py`, `gz_caminho(..., visao=True)`)
* Resumo em uma frase e quatro números (inicial, entrou, saiu, final), por
  empresa e Grupo, com aviso vermelho se não bater com o extrato.
* De onde veio (receita por cooperativa com selo com/sem nota, aportes,
  empréstimos, outras empresas do grupo) e para onde foi (rede por
  especialidade e 10 maiores prestadores, salários, impostos em do mês /
  atrasados / parcelamentos / retidos, multas e juros, custos da unidade,
  obras, retiradas do sócio sempre visíveis, outras empresas, dívidas), com
  %, quantidade e maiores destinatários.
* "Dinheiro que circulou entre as empresas do grupo", com o detalhe por par
  (no Grupo, fora de entrou/saiu).
* Sem efeito em caixa com tipo, parceiro e lupa; as duas pontas das
  operações entre empresas lado a lado (`operacoes_entre_empresas`).
* 15 maiores destinatários, alertas em linguagem simples, comparação com o
  período anterior (depois do corte, parâmetro `gz_fin.data_corte`), linha do
  tempo do saldo com dias negativos, aviso do mês de abertura.
* Bloco do contador com uma frase explicando cada linha.

**Tela** (`wizards/gz_caminho_tela.py`): blocos 1 a 5, lupa em cada valor
(abre os lançamentos em outra aba, `gz.relatorio.gerencial.linha` com
`aml_ids`), bloco do contador recolhido, gráfico do saldo e o botão **PDF de
uma página** (`report/gz_caminho_resumo.xml`).

A DRE gerencial (`tipo=dre`) não muda: o rateio só existe no Caminho.

## 19.0.42.15.0 — Conciliação, Caminho do Dinheiro (2ª entrega) e transferências

Defeitos do prompt de 09/10/2026, cada um com teste que falha no código
anterior.

**Caminho do Dinheiro e DRE gerencial** (`tests/test_caminho_correcoes.py`,
`tests/test_caminho_degraus.py`)
* **A4** — conta de trânsito decidida pela conciliação: casada com o banco
  da própria empresa → **PROPRIA**; perna oposta na empresa irmã (mesma
  raiz de CNPJ, valor oposto, até 5 dias) → **TRF** com o par no detalhe;
  sem par → TRF avisando.
* **A7** — rótulos de conta da DRE pelo código da empresa do lançamento.
* **A8** — mútuo no detalhe por "entradas/saídas" (pelo sinal).
* **A10** — métodos públicos do relatório recusam empresa fora de
  `user.company_ids` (AccessError); superusuário segue livre.
* **A13** — contas de resultado pelo TIPO, com aviso das que estão fora do
  prefixo configurado.

**Conciliação** (`tests/test_conciliacao_correcoes.py`)
* **B15** — rotina diária devolve à fila as linhas adiadas vencidas.
* **B16** — pendências procuram a atividade do "adiar" no lançamento da
  linha (onde o `extrato_adiar` a cria), além da própria linha.
* **B18** — assistente "Criar regra" calcula padrão e nome a partir da
  linha; criado por código, nasce preenchido.
* **B21** (parte deste módulo) — Reverter devolve a linha à fila quando a
  classificação está no próprio lançamento do extrato.

**Transferências** (`tests/test_transferencias_correcoes.py`)
* **C25** — voltar a rascunho, cancelar e confirmar de novo valem para as
  duas pernas da transferência interna; recusado se uma perna já casou com
  o extrato.
* **C26** — modo grupo salva pela tela: diário de destino opcional e
  filtrado pela empresa de destino.
* **C27** — as duas pernas da transferência de grupo se conhecem
  (`gz_transferencia_par_id`); estorno, cancelamento e rascunho valem para
  as duas.

## 19.0.42.14.0 — Caminho do Dinheiro: o que se escondia em "Não classificado" (grupo A, 1ª entrega)

Defeitos do prompt de 09/10/2026, cada um com teste que falha no código
anterior (`tests/test_caminho_correcoes.py`, `tests/test_caminho_degraus.py`).

* **A1** — contas de passagem descobertas pelo Odoo: transitória de cada
  diário, contas pendentes dos métodos de pagamento, transitória padrão e
  conta de transferência da empresa. `gz_fin.contas_passagem` ficou só para
  acréscimos (vazio por padrão).
* **A2** — "Sem efeito em caixa" segue a conciliação até o banco: mútuo,
  retirada e guia em Diversos casados com o extrato saem da lista.
* **A3** — degrau **IMPL** (implantação de saldo casada com o extrato), logo
  abaixo do saldo inicial. Título anterior ao corte pago no período → ABERTO.
* **A5** — degrau **EST**: pagamento e estorno, os dois no banco, somam zero
  num degrau próprio (antes: NC + "sem extrato").
* **A6** — rateio pela fração de cada conciliação sobre a linha: recebido a
  maior, o excedente fica em ABERTO, não na receita.
* **A9** — ciclo de conciliação vai para NC com o motivo (era um `return`
  mudo).
* **A12** — degrau **CONC** (passou pelo banco, contrapartida parada em conta
  de passagem sem conciliação) e aviso dos pagamentos registrados que ainda
  não chegaram ao extrato (`registrado_sem_extrato`).
* Degrau com lançamentos aparece mesmo somando zero.
* Parte de **A7**: os rótulos de conta do Caminho usam o código da empresa do
  relatório (a DRE fica para a 2ª entrega).

## 19.0.42.13.0 — Painel: um seletor só, no topo

O seletor de período saiu de dentro dos cards e foi para o seletor do topo,
que já existia: Mês anterior · Este mês · 3 · 6 · 12 · 24 meses. Vale para
os cards de resultado, a DRE do painel e o gráfico. Nas janelas, os cards
mostram a soma ("Receita · últimos 3 meses"), comparada com a janela
anterior de mesmo tamanho. O padrão continua: até o dia de corte, mês
anterior; depois, este mês.

Saldo em banco: com várias empresas, só o total — uma linha por conta de
cada empresa poluía o card. Com uma empresa, as três maiores contas.

## 19.0.42.12.1 — Painel: data do último extrato pelo ORM

`SELECT MAX(s.date) FROM account_bank_statement_line s` derrubava o painel
inteiro: a linha de extrato herda do lançamento (_inherits), e a data mora
em account_move. Agora pelo ORM. O verificar.py ganhou a regra.

## 19.0.42.12.0 — Painel: card "Saldo em banco" e período dos cards de resultado

**Saldo em banco.** O card existia no servidor desde uma rodada anterior,
mas a tela não o desenhava. Agora aparece entre "Saldo em caixa" e "Total
disponível", com o saldo CONTÁBIL das contas bancárias (diários do tipo
banco), uma linha por conta e a data do último extrato importado. O "Total
disponível" mostra a soma explícita: banco + caixa (+ a conciliar).

**Período.** Receita, despesa e resultado vinham de uma consulta própria e
liam sempre o mês corrente — R$ 0,00 e −100% no dia 1º. Agora:
* vêm do MOTOR DA DRE GERENCIAL (uma fonte só com o relatório);
* até o dia de corte (`gz_fin.painel_dia_corte`, padrão 5) o painel abre no
  mês anterior; depois, no atual; seletor com mês atual, anterior e os
  últimos 12 meses — que vale também para a DRE do painel;
* comparação justa: mês fechado contra o anterior inteiro; em andamento,
  contra o mesmo intervalo de dias; sem lançamento, "mês em andamento" e
  nenhum percentual;
* o título diz o mês: "Receita de setembro/2026".

## 19.0.42.11.0 — Caminho do Dinheiro: parcela paga vai inteira para a natureza

A lista de referências mostrou o defeito que os ids escondiam: pagar UMA
parcela de uma nota (ex.: material elétrico em 4 parcelas) repartia o
valor também pelas OUTRAS parcelas em aberto. A nota inteira ia para
"Investimentos" (-16.417,58) e as parcelas voltavam como "sem documento"
(+12.312,00) — líquido -4.105,58, o valor pago. Agora as outras parcelas
da mesma conta a pagar saem da base do rateio. FOR, setembro: Investimentos
de -349.696,54 para -219.570,96; "sem documento" de +123.243,18 para
-6.882,40 (um pagamento real sem nota conciliada). Saldo final inalterado.

Rótulo: "NF-e" só quando a referência da nota é um número; se já começa por
NF, fica como está; descrição vai com o nome do lançamento.

## 19.0.42.10.0 — Caminho do Dinheiro: o degrau pelo produto (01/10/2026)

O Caminho do Dinheiro fechava o saldo ao centavo, mas jogava em "Não
classificado" valores com categoria conhecida (FOR, setembro: R$ 232.302,26
da conta de transferência 1.01.01.12.00 e R$ 123.243,18 de fornecedores).

**Causa.** Nas contas de passagem, o degrau era decidido só pela
conciliação. A transferência entre empresas nunca se concilia dentro de uma
só (o par está no livro da outra), e o pagamento ainda não ligado à nota não
tem par. As linhas de transferência já traziam o produto [TRF].

**Nova ordem de decisão** (só no Caminho): 1. produto do catálogo (sigla da
categoria); 2. conta (gz_sigla_gerencial, ou o mapa de códigos
`gz_fin.contas_sigla_caixa`, por prefixo — nunca id); 3. conciliação até o
documento; 4. "Não classificado", que continua sendo o alarme.

**Degrau novo, na operação:** "± Pagamentos e recebimentos sem documento
conciliado" (contas a pagar/receber sem conciliação). O dinheiro saiu ou
entrou do banco, então o saldo continua fechando; como não está na DRE,
aparece na ponte "competência x caixa", com a linha "dos quais".

**Referências por pagamento e documento:** cada degrau lista de onde veio
o valor — "NF-e 22892 · parcela 1 · R$ 4.105,58" — em vez de ids de linha.
"Parcela" só aparece quando a mesma nota foi quitada por mais de um
pagamento, na ordem das datas. O valor de cada referência é a parte
proporcional, e os centavos são distribuídos pelo maior resto: a soma da
lista bate EXATAMENTE com o total do degrau. Acima de 30, as menores viram
"+ N outras referências". Os ids continuam (o "ver lançamentos" usa).

**Não muda:** a DRE (usa `_classificar_linha`, intocada), a conferência de
saldo, o "Não classificado", a conta 999999.

## Guarda de idioma — segunda tentativa

A primeira versão usava `active_test=False` e **falhou de novo**.

O registro de `res.lang` existe no banco mesmo desativado — é o
catálogo de idiomas que o Odoo instala sempre. O que ele recusa é
escrever em idioma NÃO ATIVO.

`active_test=False` era exatamente o oposto do que a verificação pede:
mandava incluir os inativos, e é justamente o inativo que causa o erro.

O `search` padrão já filtra por `active`. A guarda virou uma linha.

---

## Guarda de idioma nas traduções

**Instalação do zero abortava** com `UserError: Invalid language code:
pt_BR`.

`aplicar_traducoes` e `aplicar_traducoes_fluxo` escrevem com
`with_context(lang="pt_BR")` sem verificar se o idioma está instalado.
Num banco novo ele não está — e o `<function>` do
`data/fluxo_traducoes.xml` derruba o carregamento.

**Por que nunca apareceu:** no banco de trabalho o português já estava
ativo. Descoberto em 30/08/2026, na primeira tentativa de rodar a suíte
de testes num banco limpo.

É assim que erro de instalação limpa passa meses despercebido — só
aparece para quem instala do zero, e ninguém instala do zero.

`_pt_br_ativo(env)` verifica antes; sem o idioma, registra no log e
segue. Instalar o português depois e atualizar o módulo aplica as
traduções.

---

## 19.0.21.6.0 — 2026-08-29 (linha de extrato esquecida)

MINOR: bloco novo de pendência.

### Acrescentado

- **"Linhas de extrato paradas há mais de 21 dias"**, separado do bloco
  geral `extrato`.

  Aquele lista tudo que não foi conciliado — inclusive o que chegou
  ontem, e que é normal estar ali. Numa importação semanal, as quarenta
  linhas novas afogam as três que estão paradas desde março. E são
  essas três que importam: enquanto existirem, o saldo contábil não
  bate com o do banco e a diferença não tem explicação registrada em
  lugar nenhum.

  **Quem adiou conscientemente não aparece.** O `extrato_adiar` agenda
  atividade com prazo e responsável; essa linha tem dono, e cobrá-la de
  novo seria ruído. O bloco procura o oposto: a linha que ninguém
  tocou.

  21 dias, e não 7: a importação aqui não é diária, e cobrar a linha da
  semana passada geraria alarme em cima do fluxo normal.

### Origem

Lacuna encontrada na comparação com o mercado — e que nem Xero, nem
Conta Azul, nem Omie tratam: todos mostram "o que falta conciliar",
nenhum mostra "o que está parado há tempo demais".

---

## 19.0.21.5.0 — 2026-08-29 (I4 fechado em código)

MINOR: item novo no bloco de prontidão.

### Acrescentado

- **Diário de banco sem conta pendente** aparece na prontidão do fluxo
  projetado. Sem conta pendente, o pagamento é conciliado na hora e não
  existe "dinheiro em trânsito" a projetar — não é erro, mas explica um
  total de trânsito zerado.

  Era uma das perguntas que a auditoria mandava fazer ao banco à mão. A
  resposta agora aparece na tela de quem opera, que é onde ela decide
  alguma coisa.

---

## 19.0.21.4.0 — 2026-08-29 (F3)

MINOR: a projeção passa a incluir uma quarta perna.

### Corrigido

- **Dinheiro em trânsito sumia da projeção de caixa.** Um pagamento
  registrado e ainda não conciliado cai entre as duas pernas: some da
  CARTEIRA (o título fica com residual zero) e do SALDO (está na conta
  pendente do diário, que não é `asset_cash`). Um PIX de R$ 20.000
  recebido ontem simplesmente não aparecia, e quem perguntava "quanto
  tenho dia 30" recebia menos do que tinha.
- `_gz_pagamentos_em_transito` devolve no mesmo formato dos títulos,
  para cair nos mesmos baldes sem código de exceção. Posicionado por
  `effective_date or date` — cheque bom para o dia 30 é entrada do dia
  30; PIX de ontem é de ontem.

### Testes

- `tests/test_fluxo_transito.py`, incluindo o que impede painel e
  assistente de voltarem a responder números diferentes à mesma
  pergunta.

---

## 19.0.21.3.0 — 2026-08-29 (parte D)

MINOR: campo novo `gz_data_base_reajuste`.

### Corrigido

- **Crédito não aplicado somava como "vencido a receber" (F9).** Nota de
  crédito de cliente tem `amount_residual` negativo numa conta a
  receber: sem filtro de sinal, ela entrava na lista de cobrança e
  SUBTRAÍA do total. O painel mostrava menos vencido do que havia, e a
  diferença era plausível demais para alguém desconfiar.
- **Contrato migrado nascia com reajuste vencido (F8).** A base do
  cálculo era `date_start`: um contrato de 2023 cadastrado hoje com o
  valor já corrigido acusava reajuste pendente no primeiro dia, e
  aplicá-lo cobraria duas vezes o mesmo aumento. Agora a precedência é
  `gz_ultimo_reajuste` → `gz_data_base_reajuste` → `date_start`.

### Testes

- `tests/test_numeros_financeiros.py`.

---

## 19.0.21.2.5 — 2026-08-29 (parte C)

PATCH.

### Corrigido

- Teto por rodada em `_cron_generate_invoices` (ordenado por `date_next
  asc`: contrato atrasado fatura antes do que vence hoje),
  `_gz_cron_retomar_suspensos` e `_gz_cron_avisar_reajustes`.
- `read_group` obsoleto no painel: agora tenta `formatted_read_group`,
  `_read_group` e `read_group` em ordem, e **declara no log qual
  respondeu** — quando o número surpreender, dá para saber o caminho sem
  abrir código.
- `action_gz_contrato_reajustes` pedia `form` sem formulário definido, o
  que faz o Odoo montar uma tela genérica com os campos soltos. O modelo
  é histórico e somente leitura; `view_mode` agora é só `list`.

---

## 19.0.21.2.4 — 2026-08-29

PATCH.

### Corrigido

- **Duplicatas contadas em dobro.** O auto-join usava `m2.id <> m1.id`,
  que é simétrico: o par (A,B) voltava como `m1=A` e como `m1=B`, e a
  tela exibia 2 para uma duplicata. O operador procurava um segundo par
  inexistente.
- **Conta com movimento e sem nenhum extrato deixou de escapar.** A
  varredura pulava todo diário sem extrato, com a justificativa de que
  podia ser recém-criado — e a justificativa vale enquanto ele não
  movimenta. A distinção certa é entre "conta nova" e "conta que ninguém
  concilia", e quem responde é a existência de lançamento.
- **Dia fixo de faturamento não se aplica mais a ciclo semanal.**
  `replace(day=...)` rodava para qualquer `interval_type`, e um contrato
  semanal com "dia 5" passava a faturar mensalmente sem que nada
  avisasse.

### Testes

- `tests/test_pendencias_contagem.py`.
