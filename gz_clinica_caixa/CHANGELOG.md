# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

Primeira entrada deste arquivo. O histórico anterior à 19.0.1.2.0 não é
reconstituído: é a mesma política dos outros módulos (`VERSIONAMENTO.md`
§4).

## 19.0.1.6.2 — 2026-12-15 (obra ARQ, F2: o relógio único dos testes)

PATCH (só testes; sem migração).

- `RelogioDaUnidade` vem do dono, `gz_base/tests/relogio.py` (antes, pelo `gz_clinica/tests/comum.py`).

## 19.0.1.6.1 — 2026-12-05 (obra 0512, frente INTEGRAÇÃO)

PATCH (só teste; nenhum efeito no sistema). Sem migração.

- `tests/test_lote_a3_1211.py` (CLI-7): o associado titular do cenário ganha data de nascimento adulta, relativa a hoje — com o `gz_clinica` 19.0.85.9.0 (Q47) só adulto vira titular, e o `setUpClass` caía.

## 19.0.1.6.0 — 2026-11-12 (pacote 0811r: B1 Definições + B3 engenharia)

**B1** — MINOR. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Definições › Clínica › Caixa: "Contas da contabilização" no avançado (continua só para quem é da contabilidade). Ícone de prédio nos quatro settings.
- UX-4: diário do dinheiro (e, opcionais, fundo de troco e banco) em "As cinco unidades lado a lado".

**B3** — MINOR. Sem migração.
- **ARQ-1 — o dia do caixa é o dia da unidade** (`gz_base.hoje`): o valor padrão de `data`, o
  `gz_abrir` e o `gz_tela` usavam `context_today` (fuso do USUÁRIO): quem operava com o fuso em
  branco às 22h de Brasília abria o caixa de amanhã. Testes `test_lote_b3_1211.py`.
- **UX-7 — os tokens do visual teal vêm da fonte única** `gz_base/static/src/css/tokens_convsul.css`
  (no `web.assets_backend`, antes do `caixa.scss`); o bloco copiado saiu do `.o_gz_caixa`. Zero
  diferença de cor: os 21 valores antigos são conferidos contra a fonte em
  `gz_base/tests/test_b3_tokens.py`. As fontes Montserrat continuam deste módulo.

## 19.0.1.5.0 — 2026-11-12 (pacote 0811p, grupo A3: CLI-3, CLI-7)

MINOR. Sem migração (colunas novas; categorias novas em dados `noupdate`, criadas no `-u`).
- **CLI-3 — o primeiro dia é implantação.** Sem fechamento anterior na unidade (Cocal do Sul), o
  contado na abertura é o saldo de partida: sem motivo, sem "Quebra na abertura" (`implantacao` no
  dia). Na contabilização: conta do caixa zerada → saldo de partida contra a "Conta de implantação do
  caixa" (nova nas Configurações; em branco, lucros acumulados da empresa); conta já com o mesmo
  saldo → nada; com outro saldo → pendente, dizendo os dois números. A tela diz "Primeiro dia do
  caixa desta unidade". Os dias antigos não mudam.
- **CLI-7 — categoria do recebimento.** "Coparticipação" só para o atendimento cobrado pela regra do
  convênio; outro atendimento → "Atendimento"; o resto (taxa, acerto) → "Recebimento" (categorias
  novas, automáticas). Só os lançamentos novos; a contabilidade dos automáticos não muda.

## 19.0.1.4.0 — 2026-11-11 (pacote 0811n: depósito, recebimento desfeito, janela e visual)

MINOR. Migração `19.0.1.4.0` (pre: tira a restrição `unique(payment_id)`; post: ícones das categorias).

- **FIN-1 — depósito conta uma vez no banco.** O fechamento lançava o depósito da gaveta DIRETO na
  conta do banco (D banco / C caixa); o extrato debitava o banco de novo e a linha não tinha com o
  que casar. Agora D **conta de transferência entre contas** da empresa (`transfer_account_id`,
  conciliável) / C caixa — a linha do extrato casa com ela. Sem essa conta, o dia fecha do mesmo
  jeito e a contabilização fica pendente dizendo o que falta. Os depósitos JÁ contabilizados na conta
  do banco não são mexidos (ver relatório do pacote).
- **FIN-2 / BUG-03 / ENG-01 — o caixa acompanha o recebimento desfeito.** Recebimento em dinheiro
  cancelado, voltado a rascunho ou com outro valor depois de entrar no livro ganha o estorno
  automático no caixa aberto ("Recebimento de dd/mm/aaaa cancelado" / "corrigido (era R$ X)"); o
  corrigido e lançado de novo volta com o valor novo. Dia já fechado: o estorno entra no caixa de
  hoje. O desfeito antes do último fechamento não reaparece. O estorno automático não vai à
  contabilidade (o cancelamento do pagamento já desfez a parte dele). Índice único parcial
  `_payment_vivo_unico` no lugar de `unique(payment_id)`.
- **UIX-01** — `lerValor` com a regra da emissão rápida (A3): "1.500" sem vírgula não lança e a
  janela diz por quê; abaixo do valor, o eco "Vai lançar R$ 1.500,00".
- **UIX-06** — a janela é um diálogo (`role="dialog"`, `aria-modal`, título ligado), abre com o foco
  no valor; Esc fecha, Enter confirma.
- **UIX-04/05/08** — rótulos ligados aos campos; alvos de 44 px; teal/Montserrat da Gestão de
  Contratos por variáveis CSS (valores copiados, sem dependência); ícones `fa-*` no lugar de emoji
  (campo `icone` passa a guardar a classe; texto que não for `fa-*` vira `fa-money`).
- Testes: `test_fechar_contabiliza_sozinho` e `test_sem_conta_...` criam o diário de caixa (falhavam
  no tmpl_prod por não haver um). Tour `gz_caixa_janela` (UIX-01/06 no navegador).

## 19.0.1.3.0 — 2026-11-11 (B5: recebimento com data anterior entra no caixa aberto)

MINOR. O recebimento em dinheiro lançado depois do último fechamento com uma data anterior (ontem,
o fim de semana) não entrava em caixa nenhum — o dinheiro na gaveta virava diferença no fechamento.
Agora entra no caixa aberto, com "Recebimento de dd/mm/aaaa lançado depois" na descrição. O que foi
lançado antes do último fechamento não reaparece (inclusive o acumulado de antes desta versão). Sem
migração.

## 19.0.1.2.1 — 2026-10-16 (onda a5 do autoatendimento: só quem opera o caixa)

PATCH: conferência de acesso; nenhum campo, tela ou dado novo.

### Só quem opera o caixa

- `gz_tela`, `gz_abrir`, `gz_lancar`, `gz_fechar` e `gz_estornar` são
  chamados pela tela (`orm.call`) e gravam em `sudo`. No Odoo 19 o `call_kw`
  não confere ACL nem ids: o portal e qualquer usuário interno da unidade (a
  secretária do autoatendimento inclusive) operavam o caixa por RPC.
- Agora, antes do `sudo`, `_gz_conferir_operador`: fora de `su`, só quem tem
  **Caixa da recepção** (`group_caixa_recepcao`, que a recepção da clínica
  implica) e numa unidade **ativa** no seletor de empresas.
- **Mensagem nova** para quem não opera o caixa: "Só quem opera o caixa da
  recepção abre, lança, estorna e fecha o caixa." (erro de acesso). Caixa de
  outra unidade continua com "Este caixa é de outra unidade."

### Conferência do contabilizar

- `action_contabilizar` (o "tentar de novo" do financeiro) confere a escrita
  do dia (`check_access("write")`) antes do `sudo`: o financeiro da unidade A
  não contabiliza mais o caixa da B por `call_button`.

Testes: `tests/test_rpc_privado.py` (tarefa AC8 da onda a5).

## 19.0.1.2.0 — 2026-10-13 (upgrade clínico: relatórios do caixa e cartão no painel)

MINOR: telas, ACL e cartão novos. Nada sai deste módulo.

### Contexto

O "Fechamento de caixa" antigo, que morava no `gz_clinica`
(`gz.clinica.caixa`), foi **removido** no `gz_clinica` 19.0.84.0.0. O caixa
do dia é o deste módulo. Os registros soltos e as tabelas do antigo saem
pela migração `post-00-caixa_antigo` do `gz_clinica`.

### Relatórios (REL-11, tarefa T10)

**"Caixas das unidades"** (`action_caixa_conferencia`)

- Abre em pivô unidade × mês, com gráfico, lista e formulário.
- Filtro "Período" (data) aberto no mês.
- Busca por Unidade; agrupa por Unidade, Situação e Mês.
- Texto de ajuda com a pergunta que o relatório responde.

**"Movimentos do caixa"** (novo, `action_caixa_movimentos_rel`)

- Pivô categoria × mês, com gráfico e lista.
- Filtros: Entradas, Saídas, Automáticos (recebimentos), Lançados à mão.
- Agrupa por categoria, tipo, unidade, quem lançou e mês.
- O período é pela data de criação do movimento (`create_date`), decisão
  aceita da T10.

**Favoritos compartilhados**

- "Diferenças de caixa por unidade, mês a mês";
- "Caixas com contabilização pendente";
- "Saídas por categoria e unidade";
- "Lançamentos à mão por quem lançou".

### Menus

- "Caixas das unidades" sai de **Recepção** e vai para **Relatórios ›
  Financeiro**, para gestor, administrador e financeiro
  (`account.group_account_user`). Em Recepção, o contador nunca via o item:
  submenu só aparece com o menu-pai visível.
- "Movimentos do caixa" fica em Relatórios › Financeiro, para os mesmos
  grupos.
- "Categorias do caixa" vai para **Configurações › Financeiro**.

### Acesso

O gestor da clínica ganha leitura de `gz.caixa.dia` e `gz.caixa.movimento`,
a pedido do integrador da onda 1. Teste:
`test_gestor_ve_caixas_das_unidades`.

A recepção continua com o caixa dela e não vê os relatórios.

### Painel (tarefa R1)

O cartão **"Caixa do dia"** (`caixa_hoje`) entra na aba Recepção do painel
da clínica (`gz.clinica.indicadores`). Ele mostra:

- o caixa de hoje de cada unidade marcada: aberto, fechado ou não aberto;
- a diferença entre o contado e o esperado, verde quando é zero;
- em vermelho, o caixa de um dia anterior ainda aberto.

O cartão lê com as regras do usuário e sai quando ele não tem ACL de
leitura do caixa.

### Mudanças que a equipe vai notar

- Sai o menu "Fechamento de caixa" antigo da Recepção (`gz_clinica`). O
  caixa é este.
- "Caixas das unidades" mudou de lugar: agora fica em Relatórios ›
  Financeiro e abre em pivô.
- O relatório novo "Movimentos do caixa" mostra para onde foi o dinheiro,
  por categoria.
- A recepção vê o "Caixa do dia" no Painel.

### Testes

- `test_caixa_relatorios.py` (6):
  - o contador (só `account.group_account_user`) vê os dois relatórios do
    caixa e nenhuma outra seção;
  - o gestor também vê;
  - a recepção fica sem os relatórios;
  - os pivôs agregam (`sum_currency`);
  - os favoritos são compartilhados.
- `test_painel_caixa.py` (4)
