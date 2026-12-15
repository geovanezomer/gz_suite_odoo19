# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.1.29.0 — 2026-11-12 (pacote 0811r, grupo B1: Definições com o rápido à mostra e o avançado recolhido)

MINOR. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Definições › Clínica › WhatsApp: "Controle de Envio" (recall) e "Frequência dos Crons" (intervalos e "Rodar agora") no avançado; à mostra ficam o modo de envio e o interruptor.

## 19.0.1.28.0 — 2026-11-12 (pacote 0811p, grupo A4: a fila não reenvia o que pode ter saído)

MINOR. Sem migração (só um valor novo na seleção do estado). Os textos ao associado não mudam.

### O que muda para quem usa
- **Lembrete em dobro, não mais (WPP-3 = FIX-9).** Quando o WhatsApp não confirma o envio (tempo
  esgotado, conexão caída no meio, erro do servidor da Evolution/Meta) ou algo falha DEPOIS de o
  provedor aceitar, a mensagem vira **Falha** com o motivo "Pode ter saído: o WhatsApp não confirmou o
  envio. Confira no celular antes de reenviar." — antes voltava à fila e o paciente recebia a D-1 ou o
  "Confirma?" de novo. O que prova que nada saiu (conexão recusada, DNS, 4xx) continua tentando até
  `wl.max_retries`, como antes. O "Enviar" da recepção continua para reenviar à mão.
- **Estado novo "Enviando".** Na rotina, a mensagem é gravada "Enviando" antes de chamar o provedor. Se
  a rotina parar no meio (o processo morreu entre a chamada e a gravação), a mensagem "Enviando" há mais
  de 10 minutos vira Falha com o mesmo motivo no próximo ciclo (`_gz_encerrar_envios_interrompidos`),
  em vez de sair de novo. Fora da rotina ("Rodar agora") nada muda.
- **Resposta pelo LID (WPP-1).** O "1"/"Confirmo" de quem chega pelo LID da Evolution (`xxxx@lid` com
  `senderPn`) acha a consulta pelo celular — o webhook da clínica usa `_evo_remetente` do Whats MKT.

### Técnico
- `_cron_dispatch`: dois savepoints por mensagem (conferências e envio); entre eles, na rotina,
  `state="sending"` + `ir.cron._commit_progress(0)`. Falha que não pode ter saído volta a `queued`.
  `_gz_pode_ter_saido(exc, chamou_provedor)`: `WlProviderError.uncertain`, ou erro que não é do provedor
  depois de chamá-lo.
- Testes: `tests/test_lote_a4_1211.py` (tag `gz_lote_a4`), vermelhos contra `6baf1a3`.

## 19.0.1.27.0 — 2026-11-11 (pacote 0811n, grupo B: a fila da clínica)

MINOR. Os textos ao associado não mudam.

### O que muda para quem usa
- **A resposta "Confirmo"/"Remarcar" chega à consulta (BUG-01).** O celular do cadastro
  (`+55 48 99999-8888`) agora casa com o remetente, com ou sem o 55 e o nono dígito
  (`res.partner._gz_donos_do_celular`, a chave da suíte), e o botão pela Meta também chega (antes a
  rota da Meta só tratava opt-out). Vale a consulta "aguardando resposta" mais próxima, das últimas
  12 h para a frente — a de ontem não leva mais a resposta.
- **Lembrete fora de hora não sai (BUG-02).** A D-1 e a H-2 (lembretes ANTES da consulta) são puladas
  quando a consulta não está mais agendada (check-in, atendimento, finalizada), quando já passou, ou
  — régua em dias — quando o dia dela não é mais o do texto ("amanhã" no próprio dia). A rotina não
  cria o lembrete que já passou da metade do prazo (consulta do mesmo dia não ganha D-1).
- **Quem remarca recebe o lembrete e a pergunta do horário novo (BUG-05, Q15).** A mensagem guarda o
  horário da consulta (`gz_data_hora_consulta`, na ficha da mensagem); a chave de "não repetir" é
  regra × consulta × horário.
- **O despacho grava a cada mensagem (BUG-04).** Na rotina, a trava do teto e a linha da consulta não
  ficam presas pelo lote inteiro (o código pedido no balcão e o check-in não esperam), e o que saiu
  não volta para a fila se a rotina for interrompida.
- **Limpeza da fila (DB-5, Q10).** Rotina diária nova "Clínica WA: limpar a fila (mais de 180 dias)":
  apaga o que terminou (enviada, pulada, cancelada, falhou, não enviada no modo restrito) há mais de
  180 dias, até 1000 por rodada. O recall fica, sem o texto e o telefone (é a trava de "não repetir").
- "Enviar" dos Contatos a fazer com um lote saindo: "O WhatsApp está enviando outras mensagens agora…
  tente de novo em um minuto" (antes esperava o lote).

### Técnico
- `gz_whatsapp_message.py`: `gz_data_hora_consulta`, `create` (o horário vem da consulta),
  `UNIQUE(rule_id, consulta_id, gz_data_hora_consulta)`, `_gz_tarde_para_enfileirar`,
  `_gz_lembrete_fora_de_hora`, commit por mensagem (`ir.cron._commit_progress(1)`, só com `cron_id`),
  `_cron_limpar_fila`, `_gz_processar_resposta` e `CONFIRM_PATTERNS`/`situacao_da_resposta` (vieram
  do controlador).
- `controllers/webhook.py`: o Evolution delega ao modelo; `WlMetaWebhookClinica` estende o gancho
  `_tratar_resposta` do Whats MKT (19.0.7.14.0).
- Migração `19.0.1.27.0/post-10-horario_da_consulta.py`: as mensagens existentes recebem o horário
  atual da consulta. Cron novo em `data/cron_data.xml` (registro novo: entra mesmo com `noupdate`).
- Teste novo `tests/test_lote_b_1111.py`.

## 19.0.1.26.0 — 2026-11-11 (A1: não perguntar de novo a quem já respondeu)

MINOR. A fila da clínica (`_cron_dispatch`) confere a confirmação da consulta antes de mandar
(`_gz_ja_respondeu`): régua agendada ao paciente com "Avisou que não vem" não sai ("Paciente avisou
que não vem"); régua com botões (a pergunta "Confirma?") a quem já confirmou não sai ("Presença já
confirmada"). O lembrete simples a quem confirmou, a régua do profissional e as de evento seguem.
Em produção, a "Confirmação H-2 (botões)" está ativa na unidade FOR. Sem migração.

## 19.0.1.25.0 — 2026-11-09 (obra 0811, lote N2a: a fila e o contato do paciente)

### O que muda para quem usa
- **A troca do celular leva a fila junto:** as mensagens da clínica ainda na fila para o paciente
  passam ao celular novo (a régua do profissional não muda).
- **Quem não recebe mensagens** (falecimento informado) não recebe nada: a fila pula ("Paciente com
  as mensagens suspensas"), o comunicado fica "sem contato", o contato a fazer recusa e fica fora da
  campanha, e o código do aceite não sai.

### Técnico
- Arquivo novo `models/contato_fila.py`; teste novo `tests/test_contato_fila.py`.

## 19.0.1.24.0 — 2026-10-22 (FW2b: o código do aceite com o e-mail)

MINOR. A ponte do código do aceite (`_gz_enviar_codigo_aceite`) devolve o resultado do WhatsApp em vez
de recusar: o `gz_clinica` junta com o e-mail (o mesmo código) e escreve o aviso para a recepção. A
espera curta e o disjuntor do Whats MKT valem (é `codigo=True`). Sem migração.

## 19.0.1.23.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — modo restrito do WhatsApp na fila da clínica.

- No restrito o despacho tira da fila o automático vencido (lembretes, regras, recall) como "Não
  enviado (modo restrito)" — estado novo `restrito`, final, que o recall também não reabre — sem
  chegar ao provedor; só a mensagem `manual` (campo novo: o "Enviar" da recepção) sai.
- A reserva do lote volta ao teto quando nada sai (antes ficava presa).
- O código do aceite leva a marca de código; o "Enviar" de UM paciente dos Contatos a fazer e o
  "Testar" da regra são envio manual; o comunicado aos associados vai só por e-mail no restrito.
- O interruptor aparece também em Configurações ▸ Clínica ▸ WhatsApp Clínico. Sem migração.

## 19.0.1.22.0 — 2026-10-20 (pacote 2010a: testes com a marca do servidor)

PATCH. Sem mudança de comportamento; sem migração.

- `tests/test_regua_correcoes.py`: a consulta no passado (montada pelo caminho do sistema) marca
  `gz_recompute_interno` com a sentinela do servidor (`gz_clinica/tests/comum.py:
  marca_do_servidor()`) — no `gz_clinica` 19.0.84.3.0 o `True` deixou de abrir a regra (FH1).
- `gz_registro_clinico` continua um dado do contexto (só protege a mensagem): o
  `controllers/documento_publico.py` segue marcando com `True`.

## 19.0.1.21.0 — 2026-10-16 (upgrade do autoatendimento, onda a4)

MINOR (o último número não bastava: a pasta `migrations/19.0.1.20.0` já aplicada seria acusada pelo
teste de padrão). Sem migração.

### O que muda para quem usa

- **"Enviar teste agora" da régua só para quem altera a regra** (o gestor). A recepção, que só lê a
  regra, disparava o WhatsApp de teste por RPC; o botão continua visível para ela, mas agora dá erro
  de acesso.
- Testes: `gz_up_inta4`.

### Correção da reauditoria (onda a5, 16/10/2026; mesma versão)

- "Rodar agora" (disparo e enfileiramento) das Configurações só para o administrador, conferido antes do `sudo`
  (`gz_up_ac8`).

---

## 19.0.1.20.0 — 2026-10-13 (upgrade clínico: confirmação única, régua na hora local, contatos a fazer)

MINOR. O campo `wl_confirmacao` sai do modelo. Os valores dele vão para o
selo único do `gz_clinica` pela migração `post-10`. As tarefas são T6
(onda 1) e R2 (onda 2).

### Confirmação única (decisões D11 e D12)

Havia dois selos de confirmação na ficha e na lista: "Confirmação" (da
automação) e "Confirmação WhatsApp" (`wl_confirmacao`, daqui). O resto do
sistema (recepção, portal, app e API) não lia este último. Agora o selo é
um só, `gz_confirmada`, do `gz_clinica`, gravado por
`gz_marcar_confirmacao(situacao, "whatsapp")`.

**Envio com botões**

- O envio deixa o selo em "aguardando resposta".
- Isso só acontece se ninguém respondeu ainda: quem já confirmou por
  telefone ou pelo portal não volta a "aguardando".
- Consulta cancelada, com falta ou finalizada não recebe o pedido.

**Webhook**

- Acha a consulta "aguardando" do telefone, a mais próxima no tempo.
- Grava "Confirmada" ou "Avisou que não vem". O botão "Remarcar" e o "não
  posso" querem dizer que o paciente não vem no horário: a vaga pode ser
  reoferecida, e quem remarca é a recepção.
- A nota no histórico entra escapada (`Markup % valor`).

**Ficha, lista e busca da consulta**

- Saem o selo "Confirmação WhatsApp" e os filtros "Confirmação pendente",
  "Confirmada via WA" e "Precisa remarcar".
- O selo, os filtros da recepção e o botão "Confirmado por telefone" estão
  no `gz_clinica`.
- As views mantêm os mesmos xmlids. Apagá-las deixaria a versão antiga no
  banco, citando um campo que já não existe, e o `-u` da automação
  quebraria.

### Régua

- **Recall vira rotina (achado A3).** O modo novo é "Rotina (sem gatilho)",
  `trigger_mode='cron'`.
  - Antes, a `rule_recall_tratamento` era do tipo evento "finalizada": o
    paciente recebia "faz tempo que não nos vemos" minutos depois de sair da
    consulta.
  - Regra de rotina nunca entra pela mudança de estado da consulta.
  - A rotina acha a regra pelo **xmlid** e exige que esteja ativa. Antes
    era a primeira regra com "recall" no nome.
  - O que nunca saiu volta à fila com o texto atual. O que já saiu não se
    repete.
  - A rotina tem teto (`limite`).
- **Janela de envio na hora LOCAL da filial da consulta (achado A5).** A
  comparação era com a hora UTC, e a régua "8h–20h" mandava das 5h às 17h
  em Brasília.
  - O formulário da regra mostra "Janela de envio (hora local da filial)"
    em todos os modos. Antes, só no modo agendado.
  - O formulário avisa quando a regra é de rotina.
- `{data}`, `{hora}` e a pré-visualização saem no fuso da filial, nunca no
  fuso de quem está logado.
- O filtro `tipo_visita` da regra ("Tipo de agendamento") aceita os 6 tipos
  de agendamento: dá para ter uma régua só para teleatendimento ou encaixe.
- Placeholder novo **`{link_agenda}`**: o .ics da consulta, com token, só
  com horário e unidade. Fica vazio quando a filial desligou os links.
- A nota "WhatsApp enviado" no histórico entra escapada.

### Consentimento para lembretes (achado A4)

O opt-in nascia desligado e nenhum caminho do dia a dia o ligava. A régua
pulava todo mundo.

- **"Aceita lembretes por WhatsApp?"** na ficha da consulta:
  - aparece para recepção, gestor e administrador;
  - só enquanto o paciente não aceitou e a consulta não está encerrada;
  - grava no cadastro do paciente, com a origem "Ficha da consulta".
- **Carimbo**: todo caminho que **liga** o opt-in grava a data e a origem.
  - Os caminhos são a ficha, a consulta, a extensão e a importação.
  - O que vier nos valores manda. Sem isso: "Portal do paciente" ou
    "Cadastro do paciente".
  - Regravar o mesmo consentimento não muda a data.
  - A data fica só leitura na ficha do paciente.
- Lista: coluna opcional "Aceita lembretes (WhatsApp)". Busca: "Agendadas
  sem aceite de lembretes".

### Contatos a fazer: o envio (R2, Q3)

A lista é do `gz_clinica`. O envio pelo WhatsApp é daqui
(`models/contato_whatsapp.py`).

**Motivos operacionais** (confirmação, desmarcou, retorno, falta,
orçamento, tratamento)

- Saem por clique, um paciente por vez, por `send_text_safe`.
- Respeitam sempre o opt-out do `wl.consent`, o modo teste e o teto por
  hora.
- Não exigem o aceite de lembretes automáticos.

**Motivos de relacionamento** (em risco, inativo, aniversário)

- Só saem com `wl.consent.state = 'opted_in'`.
- Sem aceite, o clique é recusado com o motivo.

**Botões**

- O WhatsApp da linha fica invisível sem telefone.
- "Enviar WhatsApp em lote" cria uma `wl.campaign` em **rascunho**, só com
  quem pode receber. A recepção revisa e dispara pela campanha.
- O envio fica registrado no histórico do paciente.

**Modelos e assistente**

- 9 modelos `wl.message.template` (noupdate), um por motivo. Nenhum cita
  procedimento, exame, tratamento ou diagnóstico. A única variável é
  `{nome}`.
- O assistente `gz.clinica.contato.whatsapp.wizard` tem ACL para recepção e
  gestor.

### Correções da auditoria independente (13/10/2026, achado A-05)

Mesma versão (nada desta entrega foi para produção). Decisão 4 do dono:
"link Google + .ics com UID fixo na confirmação do WhatsApp e no portal".

- **`{link_agenda}` traz o Google e o .ics.** Antes só o .ics. O texto é
  "Salvar na agenda:", uma linha "Google: <link>" e uma "iPhone/Outlook:
  <link do .ics>". Os links levam só horário, unidade e endereço. Fonte
  única do texto: `gz_texto_link_agenda` (régua, pré-visualização da régua
  e contatos a fazer). Vazio quando a filial desligou os links da agenda.
- **Linha que é só uma variável vazia sai da mensagem**
  (`gz_substituir_variaveis`): com os links desligados, `{link_agenda}` não
  deixa linha em branco a mais. Variável no meio da frase continua virando
  vazio.
- **Réguas semeadas**: "Confirmação de agendamento" e "Lembrete D-1" ganham
  a linha `{link_agenda}` logo depois do endereço (instalação nova). A
  "Confirmação H-2" (com botões) fica sem: duas horas antes não há o que
  agendar, e a mensagem com botões tem corpo limitado.
- **Contatos a fazer**: o modelo "Confirmar consulta de amanhã" ganha
  `{link_agenda}` numa linha própria. O envio de um paciente preenche o
  link. No lote (campanha), a linha sai do texto, porque a campanha não
  conhece a consulta. Antes, a campanha recusaria o texto.
- Testes: `tests/test_fix_link_agenda.py` (etiqueta `gz_up_fix_telas`). O
  teste dos 9 modelos aceita `{link_agenda}` na confirmação.

### Migrações 19.0.1.20.0

| Arquivo | O que faz |
|---|---|
| `post-10-confirmacao.py` | `wl_confirmacao` → `gz_confirmada`, só onde o selo está vazio. O mapa é: pendente → aguardando; confirmada → confirmada; recusada → desmarcou. Canal "whatsapp". `gz_confirmada_em` fica vazio, porque a hora da resposta não foi guardada. Idempotente; inerte sem a coluna. |
| `post-20-recall.py` | `rule_recall_tratamento` (noupdate): `trigger_mode='cron'`, `trigger_estado=NULL`. Mensagens dessa regra ainda na fila passam a "cancelado", com o motivo registrado. O que já foi enviado fica. |
| `post-40-link_agenda.py` | Auditoria A-05. Põe a linha `{link_agenda}` em `rule_confirmacao_agendamento` e `rule_lembrete_d1` (noupdate), só onde o corpo ainda é EXATAMENTE o de fábrica da v83. O texto novo é o da instalação nova. Texto editado pela clínica, a H-2 e as cópias não semeadas ficam. Idempotente. Checagem C3.17. |

Na instalação nova, `data/rule_demo_data.xml` já cria o recall como rotina.

### Mudanças que a equipe vai notar

- **Um selo só de confirmação**: some a coluna "Confirmação WhatsApp".
- **O recall deixa de disparar a cada consulta finalizada.**
- **A janela de envio passa a ser hora local.** Janelas cadastradas "em
  UTC" (ex.: 11–23) precisam voltar para 8–20. Antes do deploy, liste as
  regras com início da janela ≥ 10 e avise o dono.
- A ficha da consulta pergunta se o paciente aceita lembretes.
- Os "Contatos a fazer" ganham o botão de WhatsApp e o envio em lote
  (campanha em rascunho).
- **Pendência do dono** (advogado/DPO): a base legal do lembrete
  operacional sem opt-in.

### Testes

- **`test_regua_correcoes.py`** (20):
  - janela no fuso da filial;
  - recall: não enfileira ao finalizar, pelo xmlid, desligado, retoma o que
    não saiu, não repete o enviado;
  - envio com botões e o selo único;
  - carimbo do opt-in e toggle da consulta;
  - filtro teleatendimento;
  - migrações post-10 e post-20;
  - webhook.
- **`test_contato_whatsapp.py`** (9):
  - relacionamento exige opt-in, e o opt-out bloqueia;
  - operacional por clique;
  - telefone e teto;
  - `{link_agenda}`;
  - lote só com os permitidos;
  - os 9 modelos sem dado clínico;
  - botões.

---

## 19.0.1.10.0 — 2026-08-29 (decisão D6)

MINOR: o formato do token mudou; links já enviados param de valer.

### Corrigido

- **O token do documento clínico era adivinhável.** Era
  `sha256("gz_clinica_wa:{tipo}:{id}:{create_date}")[:32]` — hash de
  dados inteiramente previsíveis: tipo na URL, id sequencial,
  `create_date` com resolução de segundo. Com 72 h de validade, 259.200
  candidatos, sem rate limit na rota. Agora é HMAC com `database.secret`.
- **Comparação em tempo constante** (`compare_digest`).
- **Rastro do download** no chatter do paciente, com IP. A rota entrega
  receita e atestado a quem tiver o link e não deixava registro nenhum:
  numa reclamação, a clínica não conseguiria dizer se o documento foi
  baixado.

**Decisão registrada:** prazo + registro, sem uso único. Uso único
quebraria o caso comum — o paciente abre o link, fecha, e reabre depois
pelo histórico do WhatsApp.

---

## 19.0.1.9.2 — 2026-08-29 (parte C)

PATCH.

### Corrigido

- Teto por rodada no `_cron_enqueue`, ordenado por `data_hora asc` — com
  teto, a confirmação da consulta de amanhã precisa sair antes da da
  semana que vem.

---

## 19.0.1.9.1 — estado em 29/08/2026

Primeira entrada. O `VERSIONAMENTO.md` §4 exige `CHANGELOG.md` por
módulo desde a Fase 0, e nenhum dos 24 módulos tinha o arquivo — a
auditoria de 29/08/2026 registrou isso como pendência.

O histórico anterior a esta data não é reconstituído: a versão instalada
no banco governa a execução de migrações, e inventar entradas passadas
daria a impressão de um registro que não existiu. A política vale **a
partir daqui**.

Alterado nesta data: teto por rodada no `_cron_enqueue`,
ordenado pela consulta mais próxima — com teto, a confirmação de amanhã
precisa sair antes da da semana que vem.
