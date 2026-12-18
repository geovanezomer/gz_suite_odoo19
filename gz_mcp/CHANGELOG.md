# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.54.6.0 — 2026-12-17 (RT27 fase 1: a reforma não liga em silêncio)

MINOR (sem migração; o `input_schema` de `configuracao_definir` ganha `token`, dado noupdate=0).
Requer `gz_emissao_notas_focus` 19.0.18.25.0.

- `configuracao_definir` com `gz_rt_ativo`: duas fases pelo `gz.mcp.plano` que o gateway já usa
  (cheques, conciliação, faturas). Sem `token`: devolve a prévia do dono
  (`res.company._gz_rt_previa`) e o token, nada gravado (com pré-requisito faltando, devolve os
  bloqueios). Com o `token`: `_gz_rt_ligar(assinatura)` (recusa se a situação mudou) ou
  `_gz_rt_desligar()`. `gz_rt_ativo` vai sozinho na chamada. Token de outra empresa, repetido ou
  de outro usuário é recusado (regras do `gz.mcp.plano`).

## 19.0.54.5.0 — 2026-12-17 (RT27 E12: adaptadores da reforma)

MINOR (sem migração). Requer `gz_emissao_notas_focus` 19.0.18.23.0.

- `nota_conferir_tributos`: ids filtrados pelas empresas da chamada + `check_access` (SEG-9,
  vermelho em 5ed8682); devolve a regra (`_gz_rt_regime_da_nota`) e a conferência com o XML; a
  regra "000001 suspeita" passou para o focus (`_gz_alerta_classificacao`).
- `emissao_diagnostico` com `move_id`/`move_ids`: o diagnóstico da nota montado pelo dono
  (`_gz_rt_diagnostico`): regra, competência, dCompet, vServ, previsto × XML, retenções
  retiradas, pendências; sem payload bruto.
- `fatura_criar`: `competencia` e `total_contratado`, só gravados (a normalização e o embutido
  são do focus).
- `update_record`/`gravar_lote`: gancho genérico `_gz_rt_campos_protegidos()` do modelo — o botão
  da reforma, as contas e o resultado da conferência são recusados, apontando
  `configuracao_definir` (SEG-8).
- `configuracao_definir`: recusa empresa fora das empresas do usuário.
- Teste `test_rt27_e12_mcp` (T73–T76, T45 pelo MCP).

## 19.0.54.4.3 — 2026-12-17 (RT27 E3: F2)

PATCH. `nota_conferir_tributos` deixa de recalcular a base pelo `price_subtotal` (o serviço
bruto, com o ISS em duas pernas) e chama os donos `_gz_valores_fiscais()` e
`_gz_ibs_cbs_previsto()`; devolve `notas` (competência, serviço, base, CBS/IBS lançados e
previstos). Teste `test_rt27_conferir_tributos` (T14).

## 19.0.54.4.2 — 2026-12-17 (RT27 E2: competência, F1)

PATCH. `nota_conferir_tributos` deixa de calcular a competência (`invoice_date or date or
context_today`) e chama o dono `account.move._gz_competencia()` (gz_emissao_notas_focus
19.0.18.14.0).

## 19.0.54.4.1 — 2026-12-15 (obra ARQ, limpeza 1)

PATCH. Sem migração, sem efeito externo observável.

- Limpeza: remove `ai.tool._gz_diario_do_lancamento_extrato`, `gz.nfe.recebida._gz_eh_prestador_pj`, `gz.nfe.import.wizard._gz_linhas_tem_conta_propria` sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).
- Só log: `gz.codigo.servico.conta.gz_semear_ncm`, `gz.nfe.recebida.action_gz_revincular_parceiro` passa a registrar `warning` ("método marcado para remoção chamado") a cada chamada, para a janela de 30 dias; nada mais muda. Teste `test_limpeza_log_0612`.

## 19.0.54.4.0 — 2026-11-12 (pacote 0811r: B1 Definições + B2 "O que falta configurar")

**B2** — MINOR. Sem migração.
- `configuracao_pendente` virou adaptador fino (regra 2 do projeto: gateway): lê o ponto
  `res.company._gz_pendencias()` do gz_base, o mesmo da tela "O que falta configurar". As ~30
  verificações foram para os módulos donos (gz_emissao_notas_focus: empresa e Focus;
  gz_financeiro_br: diários, contas, categorias, produtos, impostos, comissão; gz_clinica:
  procedimentos, especialidades, profissionais, indicações; gz_addons: PJ sem empresa).
- A resposta é a MESMA (chaves, textos, gravidade, ordem, consolidado):
  `tests/test_configuracao_pendente_mesma_saida.py` compara com a implementação de antes,
  congelada no teste como oráculo. Única diferença: se uma verificação quebrar, a lista traz
  "Não deu para verificar: …" em vez de a ferramenta inteira falhar.

**B1** — MINOR. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Empresa › aba Focus NFe: "Sincronização de notas recebidas" (cursores e "Recuperar histórico") só no modo desenvolvedor. Definições: ícone de prédio em conta e produto padrão das notas de entrada (são da empresa).

## 19.0.54.3.0 — 2026-11-12 (pacote 0811p, A2: ferramenta só pela porta do MCP)

MINOR de segurança. Sem migração (a ACL nova entra no `-u`).

- **FIX-2 (P0) — `ai.tool.execute` privado e usuário efetivo só pela rota.**
  Qualquer interno chamava `/web/dataset/call_kw/ai.tool/execute` com
  `context={'mcp_user_id': <admin>}` e a ferramenta rodava como o
  administrador (o `ai.tool.log` o acusava). Agora:
  `execute` é `@api.private`; `_effective_uid` só aceita `mcp_user_id` com a
  marca do servidor (`CHAVE_COMO` = `MARCA_MCP`, objeto comparado por
  identidade, que JSON não transporta) — posta só pelo `/mcp_gateway` depois
  de autenticar a chave; o decorador `gz_mcp_tool` marca todo handler como
  privado (inclusive os cinco de nome público e os das pontes);
  `mail.message.execute_tool_call` privado.
- **ACL:** o usuário interno só LÊ `ai.tool`, `ai.provider` (trocar o
  `api_base` mandava a chave da IA para outro endereço) e `ai.tool.log` (a
  trilha não se edita nem se apaga); escrita para `base.group_system`.
- **UX-6:** menus, ações e a tela de ajustes do MCP em português; acentos na
  aba Focus da empresa ("Sincronização", "Recuperar histórico"). Nenhum xmlid
  mudou; `i18n/pt_BR.po` ganhou as entradas dos nomes novos.
- Testes: `tests/test_seguranca_rpc.py` (tag `gz_mcp_seg_rpc`) — RPC do
  navegador recusado, contexto forjado ignorado, ACL, e a rota `/mcp_gateway`
  com chave de API executando como o dono da chave. Os testes que simulavam a
  rota (`test_acessos`, `test_contrato_mcp`, e nas pontes
  `gz_conciliacao_mcp/tests/cenarios.py`,
  `gz_mcp_clinica/tests/test_ferramentas_agenda.py`) passam a pôr a marca.

## 19.0.54.2.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — resposta automática do bot pelo WhatsApp não sai (nem é processada) no modo restrito do
WhatsApp; o adaptador recusa como última barreira. Sem migração.

## 19.0.54.1.3 — 2026-10-13 (upgrade clínico: caixa antigo fora da área `clinica`)

PATCH: a área `clinica` de `models/gz_areas.py` deixa de listar
`gz.clinica.caixa` e `gz.clinica.caixa.linha`. São os modelos do
"Fechamento de caixa" antigo, removidos do `gz_clinica` 19.0.84.0.0 (onda 0
do upgrade clínico). O caixa do dia é o do `gz_clinica_caixa`. A restrição
correspondente saiu também do `gz_mcp_clinica` 19.0.4.0.0
(`ai_tool_access.RESTRICOES`).

### Mudanças que a equipe vai notar

Nenhuma. O assistente já não tinha o que ler ali depois da remoção do
caixa antigo.

## 19.0.54.1.2 — 2026-10-11 (conciliação v2: integração V22 e mensagem da T15)

PATCH.

* `transferencia_executar`, modo grupo: a mensagem dizia que "o saldo de X
  diminuiu e o de Y aumentou", o que deixou de ser verdade com a T15/D-9
  (gz_financeiro_br 19.0.43.0.0): as pernas ficam na conta de
  transferências internas de cada empresa e o banco só muda quando as linhas
  do extrato forem conciliadas. A mensagem agora diz isso. Teste:
  `test_transferencia_mensagem.TestTransferenciaMensagem`.
* `tests/_ponte.py` (`pular_se_ponte`): com `gz_conciliacao_mcp` instalado,
  14 testes que exercitam o motor antigo de conciliação mudam por desenho e
  passam a `skipTest` ("motor antigo desligado pela ponte gz_conciliacao_mcp
  (V-A); remover na V-B"): `test_conciliacao` (6: parcial_distribuido,
  recusa_titulos_de_parceiros_diferentes, registra_a_memoria,
  expoe_memoria_confiavel, mesmo_parceiro_pontua_mais, valor_identico),
  `test_correcoes_conciliacao` (3 B19), `test_extrato_fluxo` (1:
  adiar_sem_motivo), `test_extrato_lancar` (2: linha_ja_conciliada,
  plano_explica) e `test_memoria_conciliacao` (2: ferramenta_consulta,
  ferramenta_filtra). Sem a ponte, rodam como antes.

## 19.0.54.1.1 — 2026-10-11 (conciliação v2: T18, D-3)

PATCH: o cron semanal `cron_gz_memoria_reforcar` (`gz_cron_reforcar`)
deixa de reforçar a memória de conciliação (`gz.conciliacao.memoria`). O
reforço não era idempotente (a mesma linha contava a cada execução, D-3);
o aprendizado de conciliação agora é do `gz_conciliacao` (padrão + evento,
reconstrução idempotente) e a memória antiga não é migrada. A parte da
memória de classificação de faturas (`gz.conta.memoria`) continua igual.
Nada foi removido: modelo, campos, telas e ferramentas seguem até a
limpeza V-B.

Testes: `test_prova_defeitos_conciliacao.test_d3_cron_reforcar_idempotente_memoria_conciliacao`
(passa a provar que o cron não toca a memória de conciliação) e
`test_memoria_reforco.test_nao_reforca_memoria_de_conciliacao` (substitui
o teste que exigia o reforço).

## 19.0.54.1.0 — 2026-10-10 (Caminho do Dinheiro v2)

`relatorio_gerencial` aceita `visao=true` com `tipo=caminho`: devolve
também a leitura para leigo (entrou, saiu, de onde veio, para onde foi,
dinheiro que circulou entre as empresas, maiores destinatários, alertas,
linha do tempo). Sem o parâmetro, a resposta é a de antes (mais tipo,
parceiro e pares nos movimentos sem efeito em caixa). Exige o
gz_financeiro_br 19.0.42.16.0.

## 19.0.54.0.0 — 2026-10-09 (conciliação: grupo B do prompt de 09/10)

MAJOR: `extrato_lancar`, `extrato_lancar_lote` e `extrato_transferir` não
criam mais lançamento de contrapartida em Diversos — a classificação fica
no próprio lançamento da linha do extrato (B21).

Testes: `tests/test_correcoes_conciliacao.py`, `tests/test_relatorio_multiempresa.py`.

* **A11** — `relatorio_gerencial` aceita `company_ids` (só lê).
* **B14** — OFX: "1.234,56" não vira mais zero; cp1252 tentado antes de
  latin-1.
* **B17** — `gz.conta.memoria`: NCM e código de serviço na chave de
  unicidade e fora do nível geral.
* **B19** — `aceitar_verdes` e `classificar_massa` resgatam o plano e
  aplicam só aos ids dele; `importacao_desfazer` aplica só com o token;
  `conciliacao_revisar` lê `arquivo_base64`/`conteudo`; `conciliar_aplicar`
  repassa `confirmar_parceiro`.
* **B20** — `extrato_transferir` lança na conta de trânsito da empresa (não
  no banco de destino) e casa com a outra perna se ela já existir.
* **B21** — contrapartida no próprio lançamento do extrato.
* **B22** — referência e nome comparados sem acento.
* **B23** — padrões fixos (rendimento, cheque emitido, devolvido) testados
  com conta e peso.
* **B24** — contas de encargos e da diferença automática por empresa
  (`<parâmetro>.<company_id>`), com a global de reserva só se a conta for
  da empresa; erro acionável quando falta.

## 19.0.33.1.0 — 2026-08-29 (sinal de documento)

MINOR: sinal novo na pontuação da conciliação; os pesos foram
reequilibrados.

### Acrescentado

- **`documento` como sexto sinal de `conciliar_sugerir`**: CNPJ ou CPF
  no histórico do extrato que bate com o `vat` do parceiro.

  Os cinco sinais anteriores são HEURÍSTICOS — comparam nome por
  semelhança de texto, data por proximidade, valor por tolerância. Este
  é determinístico: ou o documento é o mesmo, ou não é.

  É o que mais importa neste fluxo, que paga por PIX e DDA. O histórico
  de um PIX vem genérico ("PIX ENVIADO", "PIX QRS"), sem número de nota
  — o pior caso para o sinal de referência. Mas quase sempre traz o
  CNPJ do beneficiário.

  Raiz de CNPJ igual com filial diferente pontua 0,7: o grupo é o
  mesmo, mas afirmar identidade seria errado.

### Alterado

- **Pesos reequilibrados** para continuarem somando 1,0: `documento`
  entrou com 0,15, tirando de `parceiro` (0,20 → 0,15), `referencia`
  (0,15 → 0,10) e `historico` (0,10 → 0,05) — os mais heurísticos.

  `valor` continua em 0,40. O documento identifica o PARCEIRO, não o
  TÍTULO: um fornecedor com seis notas em aberto tem o mesmo CNPJ nas
  seis, e é o valor que diz qual foi paga. Peso maior faria o sinal
  escolher a nota errada com confiança alta — pior que não sugerir.

  **Se você usa um limiar de confiança**, ele passa a significar outra
  coisa: candidatos com CNPJ batendo sobem, os demais descem um pouco.

### Origem

Comparação com o mercado (Xero/JAX, Conta Azul, Omie, BIBlue) em
29/08/2026. Plataformas brasileiras casam por CNPJ e chave PIX; era o
sinal que faltava aqui.

---

## 19.0.33.0.0 — 2026-08-29 (F2/D1)

**MAJOR**: `titulo_baixar` ganhou o campo `via` no retorno e o encargo
passa a vir dentro do lançamento do pagamento no caminho principal.
Quem consome a ferramenta deve ler `via` antes de decidir como desfazer.

### Corrigido

- **O encargo pulava a conta transitória.** O pagamento passa pela conta
  pendente do diário (é por isso que fica `in_process`); o encargo caía
  direto na conta contábil do banco. Na conciliação, a linha de extrato
  de R$ 615 encontrava R$ 600 na transitória e R$ 15 já contabilizados
  fora do circuito — e o operador fechava com ajuste manual, todo mês,
  em cada título com juros.
- **Os dois registros não tinham vínculo.** `pagamento_cancelar` desfazia
  o pagamento e avisava que o encargo precisava ser estornado à parte.

### Como

`account.payment.register` com `payment_difference_handling='reconcile'`
— o assistente que o próprio Odoo usa no botão "Registrar pagamento".
Um lançamento só, pela transitória, cancelável de uma vez.

Os vals são montados a partir de `_fields`: campo ausente é ignorado em
vez de derrubar a ferramenta. É o padrão da casa para API que varia
entre versões, e aqui importa mais que o normal — é o caminho por onde
passa todo dinheiro.

### O caminho de reserva continua existindo

Pagamento próprio + lançamento de encargos separado, usado quando há
MAIS DE UMA natureza de encargo (o write-off nativo aceita um destino
só) ou quando o assistente não responde.

Manter os dois tem custo, e é deliberado: trocar o caminho por onde
passa todo dinheiro sem rede seria apostar que a API não muda. Ela já
mudou três vezes nesta base.

### Testes

- `tests/test_baixa_nativa.py`, incluindo o que confere que o resultado
  contábil **não depende do caminho**.

---

## 19.0.32.1.0 — 2026-08-29 (F3)

MINOR: chave nova no retorno de `fluxo_projetado`.

### Corrigido

- **`_gz_cheques_por_semana` só enxergava CHEQUE.** O filtro
  `effective_date != False` pegava apenas o PDC — único que preenche o
  campo. PIX e TED registrados e não conciliados ficavam de fora, e caem
  no mesmo buraco pelo mesmo motivo.

  A correção anterior havia parado no sintoma: cheque é UM caso de
  dinheiro em trânsito, não a categoria.
- Guarda de `None` no posicionamento: sem ela, o pagamento sem
  `effective_date` que agora entra na busca levantaria `TypeError` e
  derrubaria a projeção inteira.
- `inclui_pagamentos_em_transito` no retorno. A chave antiga
  (`inclui_cheques_a_compensar`) fica por compatibilidade.

---

## 19.0.32.0.0 — 2026-08-29 (decisões)

**MAJOR**: modelo novo e mudança no formato de retorno de
`titulo_baixar`.

### D4 · Allowlist do gateway de bots

- **`ai.bot.channel.user`**: cada identificador de plataforma ligado a
  um `res.users`. Canal sem ninguém na lista **recusa tudo**.
- **As ferramentas rodam COMO aquele usuário** (`with_user`). Antes tudo
  passava pela chave global `bot_gateway.mcp_api_key` — o que significa
  que a alçada, as áreas e o log por usuário **não alcançavam nada que
  entrasse pelo bot**. Havia uma porta ao lado da que trancamos.
- **Assinatura do provedor conferida**:
  `X-Telegram-Bot-Api-Secret-Token` e `X-Hub-Signature-256` (HMAC sobre
  o corpo bruto). Os campos existiam no modelo desde sempre e nenhum
  código os lia. O `setWebhook` do Telegram passou a registrar o
  `secret_token`.

### D5 · Alçada padrão por empresa

- `res.company.gz_alcada_padrao`, aplicado quando o usuário não tem
  alçada própria. Zero no campo do usuário significava SEM LIMITE, e
  todo usuário novo herdava isso em silêncio. Padrão baixo de propósito
  — para que a primeira operação real force alguém a decidir.

### D2 · Encargos por natureza

- Cinco destinos configuráveis (juros recebidos, juros pagos, desconto
  concedido, desconto obtido, tarifa) e **uma linha contábil por
  natureza**. Com dois destinos, juros RECEBIDOS e tarifa PAGA caíam na
  mesma conta com sinais opostos e **se anulavam**: o lançamento saía
  menor que cada parcela.
- Os parâmetros antigos continuam como reserva — base que não configurar
  os novos segue funcionando como antes. Migrar à força exigiria
  adivinhar contas do plano, que é decisão da contabilidade.

---

## 19.0.31.11.2 — 2026-08-29 (parte D)

PATCH.

### Corrigido

- **`conciliar_sugerir` fazia um `search_count` por candidato (F11).** Um
  OFX de sessenta linhas com quarenta candidatos cada disparava 2.400
  consultas para responder poucas dezenas de perguntas distintas —
  candidato do mesmo parceiro é o caso comum. Cache por (parceiro,
  empresa) no contexto da chamada, que morre com ela.
- **Guarda de `None` no sinal de data (F10).** Título postado sem
  vencimento existe — o painel tem um bloco inteiro para ele. A
  subtração levantaria `TypeError` e derrubaria a sugestão inteira, não
  só aquele candidato.

---

## 19.0.31.11.1 — 2026-08-29 (parte C)

PATCH.

### Corrigido

- `_compute_counts` do painel fazia dez `search_count` POR REGISTRO. Os
  contadores são globais: agora são calculados uma vez, fora do laço.
- Registrada no código a decisão de não pôr teto no `_cron_sincronizar`:
  a varredura é de empresas com token fiscal, e o volume mora na
  paginação por cursor da Focus.

---

## 19.0.31.11.0 — 2026-08-29 (parte B)

MINOR: modelo novo (`gz.mcp.rate.limit`) e cron de limpeza.

### Corrigido

- **O rate limit passou a contar em TABELA (A5).** O contador vivia num
  dict de módulo, e cada worker do Odoo é um processo com o seu próprio
  dict: com `workers = 2` no VPS, o teto de 30/min autorizava 60/min. E
  sumia a cada restart, devolvendo o acesso a quem estava sendo barrado.
  É o terceiro lugar desta base com o mesmo defeito — os outros dois
  (limitador do WhatsApp, pedidos de código do paciente) já haviam sido
  corrigidos assim. `pg_advisory_xact_lock` pela origem serializa
  requisições do mesmo IP sem fazer IPs diferentes esperarem.
- **CORS deixou de ser `*` (M5).** Combinado com aceitar a chave por
  `?api_key=`, qualquer página web que o usuário visitasse podia chamar
  o endpoint — que executa ferramentas capazes de baixar título e
  conciliar extrato. A origem agora vem de `gz_mcp.cors_origins`; vazio
  significa nenhuma origem de navegador, e clientes MCP não são
  navegadores, então não são afetados.
- **Chave por query string virou caminho de exceção registrado (M4).**
  Continua aceita porque as URLs remotas do claude.ai não permitem
  cabeçalho próprio, mas agora emite aviso: a chave fica no log de
  acesso, no histórico e no log do proxy, e precisa ser rotacionada se
  circulou por URL.

### Acrescentado

- `gz.mcp.rate.limit` com contagem por janela, contador de bloqueios e
  cron diário de limpeza com teto por rodada.

### Testes

- `tests/test_rate_limit.py`.

---

## 19.0.31.10.3 — 2026-08-29

PATCH. Duas correções de bug, sem mudança de contrato.

### Corrigido

- **O endpoint MCP agora reverte de verdade quando diz que reverteu.**
  `_mcp_tools_call` capturava o `UserError` e devolvia o erro JSON-RPC sem
  `savepoint` nem `rollback`. O `retrying()` do Odoo commita toda resposta
  que chega ao dispatcher sem exceção, então `titulo_baixar` deixava o
  `account.payment` postado e solto no banco enquanto informava ao
  operador "Nada foi gravado". O savepoint envolve **apenas a execução da
  ferramenta**: `_check_or_request_consent` cria o `ai.consent` e levanta
  em seguida, e esse registro precisa sobreviver ao erro.
- **A tarefa de aprovação de alçada passou a gravar em cursor próprio.**
  Ela persistia por acidente — o endpoint não revertia nada. Com a
  reversão correta, gravar na transação atual apagaria justamente o
  pedido que o aprovador precisa ver.
- **Encargos de título a RECEBER estavam com o sinal invertido.**
  `_gz_lancar_encargos` decidia o sentido por `encargos > 0` para os dois
  lados. Juros recebidos de cliente CREDITAVAM o banco: o saldo ficava
  duas vezes o valor do encargo abaixo do real, e receita financeira
  aparecia como despesa. O parâmetro `recebivel` escolhia só a conta.
- **`gz.conta.lote.wizard`**: `account_id` ganhou domínio de empresa.

### Testes

- `tests/test_endpoint_transacao.py` — primeiro `HttpCase` contra
  `/mcp_gateway`. Confere o BANCO depois da resposta, que é o único jeito
  de pegar a classe inteira de defeito acima.
- `tests/test_encargos_sentido.py` — os quatro casos (juros e desconto,
  pagável e recebível) pelo débito e pelo crédito, não pela conta.
