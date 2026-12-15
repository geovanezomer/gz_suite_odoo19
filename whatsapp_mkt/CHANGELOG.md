# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.7.16.1 — 2026-12-15 (obra ARQ, limpeza 1)

PATCH. Sem migração, sem efeito externo observável.

- Limpeza: remove `wl.group._evo_get`, a função `disjuntor_zerar` sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).
- Só log: `wl.lead.action_mark_removed`, `wl.lead.export_phones_for_group`, `wl.sequence.enrollment.action_stop` passa a registrar `warning` ("método marcado para remoção chamado") a cada chamada, para a janela de 30 dias; nada mais muda. Teste `test_limpeza_log_0612`.

## 19.0.7.16.0 — 2026-11-12 (pacote 0811r, grupo B1: Definições com o rápido à mostra e o avançado recolhido)

MINOR. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Página Configurações — Whats MKT: 26 → 12 à mostra. À mostra: modo de envio, provedor e as credenciais do escolhido, modo teste e número de teste, opt-in e lead no CRM. No avançado: disjuntor do código, URL de retorno e segredo da Evolution, versão da API e tokens do webhook da Meta, atraso, tentativas, grupo, lote, teto por hora, palavras de saída e a resposta automática. Caixa "Avançado" com o atalho.

## 19.0.7.15.0 — 2026-11-12 (pacote 0811p, grupo A4: correções que o Odoo 20 já fez)

MINOR. Sem migração; nenhum texto ao associado muda.

- **WPP-1 — remetente `@lid` da Evolution.** O remetente da mensagem individual sai de uma função só,
  `WlWebhookController._evo_remetente(data)`: telefone é o JID `@s.whatsapp.net`/`@c.us` (ou só
  dígitos); com `remoteJid` `xxxx@lid`, o celular vem de `remoteJidAlt`/`senderPn` (na `key` ou no topo
  do evento). Sem celular resolvido, a mensagem é ignorada — nenhum opt-out, contato (`wl.lead`) ou
  oportunidade é gravado pelo LID. Antes o "PARAR" ficava no LID e o paciente seguia recebendo no
  celular. Mensagens de GRUPO não mudam.
- **WPP-2 — o webhook não engole conflito de concorrência.** `sobe_se_concorrencia` (em
  `controllers/wl_webhook.py`): o que o `retrying()` do Odoo 19 repete (`PG_CONCURRENCY_EXCEPTIONS_TO_RETRY`
  + `ConcurrencyError`) sobe e a requisição é repetida; o resto continua 200. Evolution: o evento roda
  num savepoint, e o ACK (`_handle_message_ack`) também deixa o conflito subir. Meta: cada mensagem/status
  num savepoint (`_tratar_isolado`) — antes qualquer erro virava 500 (contra o "sempre 200" da própria
  docstring) e um evento ruim levava os outros da entrega.
- **WPP-3 (provedor) — envio que pode ter saído.** `WlProviderError(message, code=None, uncertain=False)`.
  Num ENVIO (texto, botões, modelo, mídia; Evolution e Meta), tempo de leitura esgotado, conexão caída no
  meio e 5xx viram `WlProviderError(uncertain=True)` ("a mensagem pode ter sido entregue; confira antes
  de reenviar"); conexão que nem abriu (recusa, DNS, TLS, tempo de CONEXÃO) vira `WlProviderError` comum
  (`nada_saiu`). Antes a exceção do `requests` subia crua. `classificar_falha` lê "resposta perdida" como
  falha de conexão (o disjuntor do código continua igual).
- **WPP-4 — resposta automática ao "PARAR" pela porta segura.** `_responder_opt_out` (Evolution e Meta)
  envia por `send_text_safe(..., source="wl_optout", finalidade="processo")`: modo restrito (não sai),
  modo teste (vai ao número de teste), teto e log. Antes saía pelo provedor direto — em homologação ia ao
  número real. A falha da resposta não desfaz o opt-out (savepoint).
- Testes: `tests/test_lote_a4_1211.py` (tag `wl_lote_a4`), vermelhos contra `6baf1a3`.

## 19.0.7.14.0 — 2026-11-11 (pacote 0811n, grupo B)

MINOR.

- **ENG-09:** o webhook da Meta RECUSA (403) quando não há App Secret (`wl.meta_app_secret`) —
  como o Evolution sem `wl.webhook_secret`. Antes aceitava qualquer POST e registrava opt-out de
  qualquer número. O handshake GET da configuração não muda.
- **BUG-04:** o envio avulso (`send_text_safe`: o código do termo, o "Enviar" da recepção) espera a
  trava do teto por hora no máximo `ESPERA_TRAVA_AVULSO` (3 s) — `consume_budget(...,
  espera_max=)`. Um lote segurando a trava: o código volta `failed` com `indisponivel` (vai ao
  e-mail); o resto, `rate_limited` com `ocupado` (tente depois). Lotes e campanhas não mudam.
- Gancho `_tratar_resposta(env, telefone, texto, botao_id)` no webhook da Meta: quem perguntou
  (a clínica) recebe o `button_reply.id`/`button.payload` antes do opt-out. Sem migração.

## 19.0.7.13.0 — 2026-10-22 (FW2: disjuntor e espera curta do código)

MINOR. O CÓDIGO de validação (`send_text_safe(..., codigo=True)`) não trava quando a Evolution cai.

### O que muda para quem usa
- **Espera curta:** o código espera o provedor no máximo ~5 s (conectar 2 s, resposta 3 s) — antes, 15 s.
- **Disjuntor:** falha de conexão, tempo esgotado, erro do servidor ou a instância avisada como
  desconectada → "WhatsApp indisponível" por N minutos (Whats MKT ▸ Configurações ▸ "WhatsApp
  indisponível por (minutos)", padrão 5), sem novas tentativas; o código segue pelo e-mail (gz_sign e
  autoatendimento). Passado o intervalo, uma tentativa sonda o provedor; deu certo, volta ao normal.
- Nenhuma exceção da Evolution chega a quem pediu o código: o retorno é `failed` com a marca
  `indisponivel` (quem não conhece a marca trata como a falha de sempre).
- Envios que não são código (campanhas, avisos, filas) não mudam.

### Técnico
- `get_provider(env, liberado=False, timeout=None)`; os provedores aceitam `timeout`.
- Estado do disjuntor na memória do processo, por banco (nos testes, por teste): gravar no banco faria
  duas pessoas pedindo código ao mesmo tempo disputarem a mesma linha (e o Odoo repetir a requisição,
  mandando o e-mail de novo). O aviso de desconexão do webhook (`wl.conexao`) abre o disjuntor uma vez.
- Parâmetro `gz_whatsapp.disjuntor_minutos` (vazio = 5, mínimo 1). Sem migração.

## 19.0.7.12.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. O interruptor "Envios de WhatsApp" (Whats MKT ▸ Configurações), chave global `gz_whatsapp.modo_envio`.

### O que muda para quem usa
- **Envios de WhatsApp: Normal ou Restrito.** No RESTRITO (o padrão: decisão do dono, porque o número
  estava sendo bloqueado pelo volume) só saem o código de validação da assinatura e os envios
  manuais (alguém clicou em Enviar/Reenviar). Campanhas, sequências, respostas automáticas e
  rotinas não mandam WhatsApp; a campanha que chega com o restrito se encerra com os destinatários
  "Não enviado (modo restrito)", e "Enviar agora"/disparo para grupos avisam que estão desligados.
- Ao voltar para Normal o retido NÃO sai de uma vez (bloquearia o número de novo).
- O "Enviar" do assistente de WhatsApp da oportunidade passa a respeitar o teto por hora.
- As rotinas não têm mais `active` no XML: o `-u` não religa a rotina que foi desligada à mão.

### Para quem desenvolve
- `wl_provider`: `PARAM_MODO_ENVIO`, `modo_envio(env)`, `modo_restrito(env)`,
  `envio_permitido(env, manual, codigo)`, `env_marcado(env, manual, codigo)`, marcas de contexto
  `gz_wa_manual` / `gz_wa_codigo`, `WlModoRestrito(WlProviderError)`, `MOTIVO_RESTRITO`.
- `send_text_safe(..., manual=False, codigo=False)` devolve o status novo `"restrito"` (FINAL:
  não repetir). O provedor (Evolution e Meta) recusa o envio sem marca no restrito.
- `wl.modo.envio._wl_garantir_padrao()` (data/modo_envio.xml): grava "restrito" só se a chave não
  existe. Estado novo `restrito` em `wl.campaign.recipient`. Sem migração.

## 19.0.7.11.0 — 2026-10-17 (WhatsApp desconectado deixa de passar em silêncio)

MINOR, sem migração. Auditoria funcional da entrega 1710b, achado A3: o celular do WhatsApp da
clínica descarregou, a Evolution avisou "desconectado" e o aviso foi só para o log — as mensagens
dos pedidos do autoatendimento se perderam e ninguém soube por quê.

### O que muda para quem usa

- **O aviso de conexão da Evolution chega a quem depende do WhatsApp.** Quando o WhatsApp da
  clínica cai ou volta (evento `connection.update` do webhook, já assinado pelo "Criar
  Instância"), o Whats MKT guarda o estado e avisa os módulos que dependem dele — uma vez por
  queda, não a cada repetição da Evolution. Hoje quem escuta é o autoatendimento do convênio:
  ele pausa as mensagens, avisa o administrador e retoma sozinho quando o WhatsApp volta.
- Aviso de outra instância da Evolution (não a das Configurações) é ignorado; "conectando"
  (a Evolution passa por ele a cada reconexão) não muda nada.

### Para quem desenvolve

- Modelo novo `wl.conexao` (sem tabela): `_wl_conexao_evento(estado, instancia, codigo)` (o
  webhook), `_wl_conexao_registrar(conectado, detalhe, origem)` (o webhook e quem envia),
  `_wl_desconectado()`, `_wl_conexao_estado()` e o **gancho** `_wl_conexao_mudou(conectado,
  desde, detalhe, origem)` — padrão vazio; estenda com `super()`. Chamado só na troca, sob
  savepoint: erro de quem escuta fica no log e não derruba o webhook.
- `wl_conexao.classificar_falha(erro)` diz por que um envio falhou, pelo texto do erro de
  `send_text_safe`: `"sem_whatsapp"` (o número não tem WhatsApp — Evolution 400 com
  `exists: false`; tentar de novo não adianta), `"conexao"` (o WhatsApp da clínica não respondeu:
  5xx, 401/403/404/408/429, rede, tempo esgotado, sem configuração — vale tentar depois) ou
  `"outra"`. `falha_em_palavras(env, erro)` dá a frase para a tela (e `falha_detalhe`, o porquê
  curto de uma falha de conexão), sem o JSON do provedor.
- Estado em `ir.config_parameter`: `wl.conexao_estado` (`conectado`/`desconectado`),
  `wl.conexao_desde`, `wl.conexao_detalhe`, `wl.conexao_origem`.
- **Fonte única do número** (integração da onda c1): `wl_conexao.numero_sem_whatsapp(resultado)`
  (o retorno de `send_text_safe` falhou porque o número não tem WhatsApp — a regra de
  `classificar_falha`: o 400 da Evolution só conta com `jid` ou `exists: false`) e
  `wl_conexao.telefone_fixo(numero)` (fixo do Brasil: DDD + 8 dígitos com o 1º de 2 a 5, como
  digitado ou normalizado, com ou sem 55/00). O autoatendimento (código, convite, fila) e a aba dos
  parados só chamam. Testes: `tests/test_c1_conexao.py` (`gz_up_fc3`, `gz_up_intc1`).

## 19.0.7.10.0 — 2026-10-16 (upgrade do autoatendimento: processo separado de divulgação)

MINOR. Migração `migrations/19.0.7.10.0/post-10-palavras.py`. Decisão do dono D4 (15/10/2026):
"o opt-out separa processo de marketing".

### O que muda para quem usa

- **Quem respondeu SAIR continua recebendo o que ele mesmo pediu.** O código de confirmação, o
  andamento e a aprovação de um pedido do autoatendimento saem mesmo para quem está em opt-out.
  Campanhas, convites, "parou no meio", régua da clínica, cobrança e RH continuam bloqueados pelo
  opt-out, como sempre.
- **"Cancelar" e "remover" deixam de descadastrar.** Eram palavras da conversa de um pedido
  ("quero cancelar", "remover meu filho") e viravam opt-out global. Continuam valendo: PARAR,
  SAIR, STOP, UNSUBSCRIBE, DESCADASTRAR e as que a casa tiver acrescentado.
- **Resposta automática ao SAIR, texto novo:** "Você não receberá mais mensagens de divulgação.
  Avisos de um pedido ou atendimento que você já começou continuam chegando."
- **A recepção é avisada quando um número com pedido aberto pede para sair** (o aviso em si é do
  autoatendimento; aqui fica o gancho que o dispara).
- Tela **Whats MKT › Configurações**: o padrão das palavras de saída é o mesmo da tela e do
  webhook (antes eram dois padrões diferentes), e os textos de ajuda explicam a regra nova.

### Migração (o que acontece no deploy)

- `wl.opt_out_keywords` gravado: saem CANCELAR e REMOVER (em qualquer grafia); as demais ficam,
  na ordem e na grafia da casa. Se só sobravam as duas, o parâmetro sai e vale o padrão do código.
- `wl.opt_out_auto_reply`: trocado pelo texto novo **só** se ainda for o padrão antigo. Texto
  escrito pela casa fica.
- Nenhuma mensagem é enviada. Idempotente.

### Para quem programa

- `send_text_safe(env, phone, text, source="generic", finalidade="geral")`. Constantes
  `FINALIDADE_GERAL`, `FINALIDADE_PROCESSO`, `FINALIDADES` em `models/wl_provider.py`.
  `"processo"` passa por cima do opt-out (modo teste, teto por hora e log continuam) e o retorno
  ganha `"optout": True` quando passou; finalidade desconhecida → `ValueError`. Sem o argumento,
  a chamada é a de sempre para todos os chamadores existentes.
- Gancho `wl.consent._wl_apos_opt_out(phone, source)`: chamado por `set_state` só na
  **transição** para `opted_out` (não a cada SAIR repetido), sob savepoint — erro de quem escuta
  vai para o log e não desfaz o opt-out. `phone` vem normalizado (só dígitos, com DDI).
- `PALAVRAS_SAIDA_PADRAO` e `RESPOSTA_OPT_OUT_PADRAO` em `models/wl_consent.py`: fonte única
  para `wl_config.py` e `controllers/wl_webhook.py`.
- Testes: `tests/test_finalidade.py` (etiquetas `gz_adesao_up`, `gz_up_ad1w`);
  `tests/test_wl_compliance.py` passa a travar que CANCELAR/REMOVER **não** descadastram.

### Correções da auditoria independente (onda a4, 16/10/2026; mesma versão)

- **Registrar opt-out à mão agora só o administrador** (gestor do Whats MKT = `base.group_system`). Os
  demais usuários internos só LEEM "Consentimentos" (ACL `wl.consent` 1,0,0,0). Antes, qualquer
  interno — até a secretária do autoatendimento — marcava por RPC o opt-out de qualquer número.
  O SAIR pelo WhatsApp (webhooks, em `sudo`) continua igual.
- A checagem de opt-out (`get_state`/`is_blocked`) lê em `sudo` e saiu do RPC: o SAIR vale para
  todo envio, mesmo de quem não vê os consentimentos.
- Fora do RPC (`@api.private`) ou com conferência de acesso antes do `sudo`: `set_state`, grupos
  e listas (`get_or_create_active_group`, `action_join`, `action_adopt_existing_group`, `create_group`),
  links rastreados, limite por hora, configurações (`get_values`/`set_values` e os botões da
  Evolution: conectar, desconectar, instância — só administrador), canal do Discuss, confirmação
  de pedido. Antes, qualquer usuário (até portal) desconectava o WhatsApp da clínica por RPC.
- Testes: `tests/test_rpc_privado.py` (`gz_up_ac6`, `gz_up_inta4`).

### Correção da reauditoria (onda a5, 16/10/2026; mesma versão)

- **O opt-out filtra sempre** (R3): `filter_allowed_phones` lê o consentimento em `sudo`, como `get_state`/`is_blocked`.
  Antes, para quem não lê "Consentimentos" (a secretária, pela regra do autoatendimento) ou com "exigir opt-in" desligado, um
  número em opt-out passava no filtro. Decoradores duplicados removidos (`gz_up_ac8`).

---

## 19.0.7.1.1 — 2026-08-29 (parte C)

PATCH.

### Corrigido

- Teto por rodada em `_cron_auto_enroll` e `_cron_process_scheduled`.
- `_compute_wl_counts` fazia um `search_count` POR LEAD: a lista de
  oportunidades do CRM com oitenta linhas fazia oitenta consultas a
  cada paginação. Agora uma agregação por telefone normalizado.

---

## 19.0.7.1.0 — 2026-08-29 (parte B)

MINOR: a rota passa a exigir token, com migração que o gera.

### Corrigido

- **`/wl/webhook/evolution` deixou de ser fail-OPEN (A7).** A rota
  aceitava TUDO enquanto `wl.webhook_secret` estivesse vazio — que é a
  configuração de toda base recém-instalada, e de qualquer base em que
  alguém tenha apagado o parâmetro. A rota registra opt-out, cria lead e
  altera estado de campanha a partir do payload. Agora recusa por
  padrão, e a comparação usa `hmac.compare_digest` em vez de `!=`.
- **O conteúdo das mensagens saiu do log (A7b).** A linha marcada
  "DIAGNÓSTICO TEMPORÁRIO" despejava o payload bruto de
  `messages.upsert` em nível INFO — o texto da mensagem do paciente e o
  número dele. Log de servidor vai para backup e sai da base sem passar
  por nenhuma das proteções aplicadas a dado pessoal. Restou o tipo do
  evento, o tamanho e as chaves de primeiro nível, que era o propósito
  declarado; o payload completo só em DEBUG.

### Migração

- `19.0.7.1.0/post-migrate.py` — gera o segredo onde ele não existe.
  **Atenção:** a Evolution API continua apontando para a URL antiga, sem
  token, e as mensagens recebidas serão recusadas com 403 até alguém
  reconfigurar o webhook ("Criar Instância"). O log da atualização avisa
  isso em nível WARNING.

### Testes

- `tests/test_webhook_portao.py`.
